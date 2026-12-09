from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from uuid import uuid4

import pytest
from fast_depends import dependency_provider as provider

from infrahub import lock
from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.branch.status_checker import BranchStatusChecker
from infrahub.components import ComponentType
from infrahub.context import InfrahubContext
from infrahub.core.branch import Branch
from infrahub.core.branch.creator import BranchCreator
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.diff.repository.repository import DiffRepository
from infrahub.core.initialization import create_branch
from infrahub.core.merge.builder import build_merge_schema_plan_builder, build_repository_import_guard
from infrahub.core.merge.repository_import_guard import RepositoryImportGuard
from infrahub.core.merge.start_gate import MergeStartGate
from infrahub.core.merge.stored_schema_reader import DatabaseStoredSchemaReader
from infrahub.core.merge.write_blocker import MergeProtection, MergeProtectionState, MergeWriteBlocker
from infrahub.core.timestamp import Timestamp
from infrahub.dependencies.registry import get_component_registry
from infrahub.exceptions import (
    BranchNotFoundError,
    LockWaitTimeoutError,
    MergeInProgressError,
    MergeRecoveryRequiredError,
)
from infrahub.graphql.mutations.models import BranchCreateModel
from infrahub.services.component import InfrahubComponent
from infrahub.workers.dependencies import build_cache, build_component, build_database, build_event_service
from infrahub.workflows.catalogue import BRANCH_CREATE
from tests.adapters.cache import MemoryCache, UnreachableCache
from tests.adapters.event import MemoryInfrahubEvent
from tests.adapters.lock import LockAction, LockTimeline, RecordingLockRegistry
from tests.adapters.message_bus import BusRecorder
from tests.adapters.workflow import HoldingWorkflowExecution, WorkflowRecorder
from tests.component.core.merge.helpers import NoRepositoryStatusReader
from tests.component.core.schema_change.helpers import load_schema_file
from tests.helpers.dependency_override import override_dependency
from tests.helpers.lock import wait_until_waiting
from tests.helpers.merge_application_doubles import FixedMergeSchemaChangeReader
from tests.helpers.workflow_override import override_workflow

if TYPE_CHECKING:
    from fast_depends import Provider

    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase
    from infrahub.services.adapters.cache import InfrahubCache

MERGING_BRANCH = "branch-being-merged"
NEW_BRANCH = "branch-created-during-a-merge"
MERGE_LOCK = "merge_branch_create"
CREATION_SHARE = f"{MERGE_LOCK}:shared"
MERGE_EXCLUSIVE = f"{MERGE_LOCK}:exclusive"
OTHER_NEW_BRANCH = "other-branch-created-during-a-merge"
NEW_BRANCH_LOCK = f"global.branch_create.{NEW_BRANCH}"
MERGE_IN_PROGRESS_TEXT = "A merge is currently in progress; writes are temporarily blocked. Please retry shortly."
MERGE_RECOVERY_REQUIRED_TEXT = (
    "A previous merge failed and left the default branch protected. Writes stay blocked until an "
    "administrator runs `infrahub recover merge`. Please contact an administrator."
)
WAIT_TIMEOUT_SECONDS = 30
WIDGET_NAME: dict[str, Any] = {"name": "name", "kind": "Text", "unique": True}
WIDGET_COLOR: dict[str, Any] = {"name": "color", "kind": "Text", "optional": True}
WIDGET_FINISH: dict[str, Any] = {"name": "finish", "kind": "Text", "optional": True}


def _widget_file(attributes: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "version": "1.0",
        "nodes": [{"name": "Widget", "namespace": "Testing", "include_in_menu": False, "attributes": attributes}],
    }


@dataclass(frozen=True)
class CreationHarness:
    creator: BranchCreator
    event_service: MemoryInfrahubEvent
    timeline: LockTimeline
    lock_registry: RecordingLockRegistry


def _creation_harness(db: InfrahubDatabase, cache: InfrahubCache) -> CreationHarness:
    timeline = LockTimeline()
    lock_registry = RecordingLockRegistry(timeline=timeline)
    event_service = MemoryInfrahubEvent()
    return CreationHarness(
        creator=BranchCreator(
            db=db,
            lock_registry=lock_registry,
            component=InfrahubComponent(
                cache=MemoryCache(), db=db, message_bus=BusRecorder(), component_type=ComponentType.GIT_AGENT
            ),
            event_service=event_service,
            workflow=WorkflowRecorder(),
            branch_status_checker=BranchStatusChecker(db=db, merge_write_blocker=MergeWriteBlocker(cache=cache)),
        ),
        event_service=event_service,
        timeline=timeline,
        lock_registry=lock_registry,
    )


async def _assert_branch_was_not_created(db: InfrahubDatabase, harness: CreationHarness | None = None) -> None:
    with pytest.raises(BranchNotFoundError, match=f"^{re.escape(f'Branch: {NEW_BRANCH} not found.')}$"):
        await Branch.get_by_name(db=db, name=NEW_BRANCH)
    if harness is not None:
        assert harness.event_service.events == []
        assert harness.timeline.currently_held() == set()


@dataclass(frozen=True)
class RefusedCreationCase:
    name: str
    state: MergeProtectionState
    applies_schema_changes: bool | None
    """What the write protection says; `None` for a value written without saying whether the merge applies schema changes."""

    expected_error: type[MergeInProgressError | MergeRecoveryRequiredError]
    expected_message: str


REFUSED_CREATION_CASES: list[RefusedCreationCase] = [
    RefusedCreationCase(
        name="merge_applies_schema_changes",
        state=MergeProtectionState.MERGING,
        applies_schema_changes=True,
        expected_error=MergeInProgressError,
        expected_message=MERGE_IN_PROGRESS_TEXT,
    ),
    RefusedCreationCase(
        name="write_protection_does_not_say_whether_the_merge_applies_schema_changes",
        state=MergeProtectionState.MERGING,
        applies_schema_changes=None,
        expected_error=MergeInProgressError,
        expected_message=MERGE_IN_PROGRESS_TEXT,
    ),
    RefusedCreationCase(
        name="merge_failed_and_is_not_recovered",
        state=MergeProtectionState.MERGE_FAILED,
        applies_schema_changes=None,
        expected_error=MergeRecoveryRequiredError,
        expected_message=MERGE_RECOVERY_REQUIRED_TEXT,
    ),
]


class TestBranchCreationDuringAMerge:
    @pytest.fixture
    def context(self, default_branch: Branch) -> InfrahubContext:
        return InfrahubContext.init(
            branch=default_branch, account=AccountSession(account_id=str(uuid4()), auth_type=AuthType.NONE)
        )

    @pytest.fixture
    def branch_model(self, car_person_schema: SchemaBranch) -> BranchCreateModel:
        return BranchCreateModel(name=NEW_BRANCH, sync_with_git=False, origin_branch="main")

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in REFUSED_CREATION_CASES])
    async def test_creation_is_refused(
        self, db: InfrahubDatabase, context: InfrahubContext, branch_model: BranchCreateModel, case: RefusedCreationCase
    ) -> None:
        cache = MemoryCache()
        await MergeWriteBlocker(cache=cache).set(
            branch=MERGING_BRANCH, state=case.state, applies_schema_changes=case.applies_schema_changes
        )
        harness = _creation_harness(db=db, cache=cache)

        with pytest.raises(case.expected_error, match=f"^{re.escape(case.expected_message)}$") as raised:
            await harness.creator.create(model=branch_model, context=context)

        assert raised.value.merging_branch == MERGING_BRANCH
        assert raised.value.identifier == NEW_BRANCH
        await _assert_branch_was_not_created(db=db, harness=harness)

    async def test_creation_is_allowed_during_a_merge_that_applies_no_schema_change(
        self, db: InfrahubDatabase, context: InfrahubContext, branch_model: BranchCreateModel
    ) -> None:
        cache = MemoryCache()
        await MergeWriteBlocker(cache=cache).set(
            branch=MERGING_BRANCH, state=MergeProtectionState.MERGING, applies_schema_changes=False
        )
        harness = _creation_harness(db=db, cache=cache)

        await harness.creator.create(model=branch_model, context=context)

        created = await Branch.get_by_name(db=db, name=NEW_BRANCH)
        assert created.status is BranchStatus.OPEN
        assert [event.branch_name for event in harness.event_service.events] == [NEW_BRANCH]
        assert [name for name in harness.timeline.acquire_sequence() if name in {CREATION_SHARE, NEW_BRANCH_LOCK}] == [
            CREATION_SHARE,
            NEW_BRANCH_LOCK,
        ]

    async def test_creation_is_refused_when_the_write_protection_cannot_be_read_and_a_branch_is_being_merged(
        self, db: InfrahubDatabase, context: InfrahubContext, branch_model: BranchCreateModel
    ) -> None:
        await Branch(
            name=MERGING_BRANCH,
            status=BranchStatus.MERGING,
            branched_from=Timestamp().to_string(),
            merge_started_at=Timestamp().to_string(),
        ).save(db=db)
        harness = _creation_harness(db=db, cache=UnreachableCache())

        with pytest.raises(MergeInProgressError, match=f"^{re.escape(MERGE_IN_PROGRESS_TEXT)}$") as raised:
            await harness.creator.create(model=branch_model, context=context)

        assert raised.value.merging_branch == MERGING_BRANCH
        await _assert_branch_was_not_created(db=db, harness=harness)

    async def test_creation_is_allowed_when_the_write_protection_cannot_be_read_and_no_branch_is_being_merged(
        self, db: InfrahubDatabase, context: InfrahubContext, branch_model: BranchCreateModel
    ) -> None:
        harness = _creation_harness(db=db, cache=UnreachableCache())

        await harness.creator.create(model=branch_model, context=context)

        assert (await Branch.get_by_name(db=db, name=NEW_BRANCH)).status is BranchStatus.OPEN

    async def test_two_creations_hold_the_branch_creation_lock_at_once(
        self, db: InfrahubDatabase, context: InfrahubContext, branch_model: BranchCreateModel
    ) -> None:
        cache = MemoryCache()
        harness = _creation_harness(db=db, cache=cache)
        first_share_taken = harness.lock_registry.gate(CREATION_SHARE)

        async with db.start_session() as first_db, db.start_session() as second_db:
            first_creation = asyncio.create_task(
                _creation_harness_with(harness=harness, db=first_db, cache=cache).creator.create(
                    model=branch_model, context=context
                )
            )
            await first_share_taken.wait_reached()
            try:
                await asyncio.wait_for(
                    _creation_harness_with(harness=harness, db=second_db, cache=cache).creator.create(
                        model=BranchCreateModel(name=OTHER_NEW_BRANCH, sync_with_git=False, origin_branch="main"),
                        context=context,
                    ),
                    timeout=WAIT_TIMEOUT_SECONDS,
                )

                assert (await Branch.get_by_name(db=db, name=OTHER_NEW_BRANCH)).status is BranchStatus.OPEN
                await _assert_branch_was_not_created(db=db)
            finally:
                first_share_taken.release()
                await asyncio.wait_for(first_creation, timeout=WAIT_TIMEOUT_SECONDS)

        assert (await Branch.get_by_name(db=db, name=NEW_BRANCH)).status is BranchStatus.OPEN
        assert [event.action for event in harness.timeline.events if event.name == CREATION_SHARE] == [
            LockAction.WAIT,
            LockAction.ACQUIRE,
            LockAction.WAIT,
            LockAction.ACQUIRE,
            LockAction.RELEASE,
            LockAction.RELEASE,
        ]

    async def test_creation_that_starts_while_a_merge_sets_its_write_protection_waits_and_is_refused(
        self, db: InfrahubDatabase, context: InfrahubContext, branch_model: BranchCreateModel
    ) -> None:
        cache = MemoryCache()
        harness = _creation_harness(db=db, cache=cache)
        merge_write_blocker = MergeWriteBlocker(cache=cache)
        gate = MergeStartGate(
            merge_write_blocker=merge_write_blocker,
            repository_import_guard=RepositoryImportGuard(status_reader=NoRepositoryStatusReader()),
            schema_changes=FixedMergeSchemaChangeReader(applies_schema_changes=True),
            lock_registry=harness.lock_registry,
            destination_branch=context.branch,
        )
        merge_lock_taken = harness.lock_registry.gate(MERGE_EXCLUSIVE)

        merge_start = asyncio.create_task(gate.block_writes(branch=Branch(name=MERGING_BRANCH, uuid=uuid4())))
        await merge_lock_taken.wait_reached()
        creation = asyncio.create_task(harness.creator.create(model=branch_model, context=context))
        try:
            await wait_until_waiting(timeline=harness.timeline, name=CREATION_SHARE)

            assert await merge_write_blocker.get() is None
            await _assert_branch_was_not_created(db=db)
        finally:
            merge_lock_taken.release()
            await asyncio.wait_for(merge_start, timeout=WAIT_TIMEOUT_SECONDS)

        with pytest.raises(MergeInProgressError, match=f"^{re.escape(MERGE_IN_PROGRESS_TEXT)}$"):
            await asyncio.wait_for(creation, timeout=WAIT_TIMEOUT_SECONDS)
        await _assert_branch_was_not_created(db=db, harness=harness)
        assert harness.timeline.acquire_sequence(prefix=f"{MERGE_LOCK}:") == [MERGE_EXCLUSIVE, CREATION_SHARE]

    async def test_merge_start_fails_and_sets_no_write_protection_when_a_creation_keeps_its_share_past_the_wait_limit(
        self,
        db: InfrahubDatabase,
        context: InfrahubContext,
        branch_model: BranchCreateModel,
        short_exclusive_lock_wait: None,
    ) -> None:
        cache = MemoryCache()
        harness = _creation_harness(db=db, cache=cache)
        merge_write_blocker = MergeWriteBlocker(cache=cache)
        gate = MergeStartGate(
            merge_write_blocker=merge_write_blocker,
            repository_import_guard=RepositoryImportGuard(status_reader=NoRepositoryStatusReader()),
            schema_changes=FixedMergeSchemaChangeReader(applies_schema_changes=True),
            lock_registry=harness.lock_registry,
            destination_branch=context.branch,
        )
        share_taken = harness.lock_registry.gate(CREATION_SHARE)

        async with db.start_session() as creation_db:
            creation = asyncio.create_task(
                _creation_harness_with(harness=harness, db=creation_db, cache=cache).creator.create(
                    model=branch_model, context=context
                )
            )
            await share_taken.wait_reached()
            try:
                with pytest.raises(
                    LockWaitTimeoutError,
                    match=(
                        r"^The lock merge_branch_create was still held in shared mode after 1 seconds; "
                        r"INFRAHUB_CACHE_EXCLUSIVE_LOCK_WAIT_SECS sets this wait limit$"
                    ),
                ):
                    await gate.block_writes(branch=Branch(name=MERGING_BRANCH, uuid=uuid4()))

                assert await merge_write_blocker.get() is None
            finally:
                share_taken.release()
                await asyncio.wait_for(creation, timeout=WAIT_TIMEOUT_SECONDS)

        assert (await Branch.get_by_name(db=db, name=NEW_BRANCH)).status is BranchStatus.OPEN
        assert harness.timeline.currently_held() == set()

    async def test_merge_sets_its_write_protection_only_once_a_creation_in_progress_wrote_its_branch(
        self,
        db: InfrahubDatabase,
        context: InfrahubContext,
        branch_model: BranchCreateModel,
        exclusive_lock_wait: None,
    ) -> None:
        cache = MemoryCache()
        harness = _creation_harness(db=db, cache=cache)
        merge_write_blocker = MergeWriteBlocker(cache=cache)
        gate = MergeStartGate(
            merge_write_blocker=merge_write_blocker,
            repository_import_guard=RepositoryImportGuard(status_reader=NoRepositoryStatusReader()),
            schema_changes=FixedMergeSchemaChangeReader(applies_schema_changes=True),
            lock_registry=harness.lock_registry,
            destination_branch=context.branch,
        )
        branch_written = harness.lock_registry.gate(f"{NEW_BRANCH_LOCK}:release")

        async with db.start_session() as creation_db:
            creation = asyncio.create_task(
                _creation_harness_with(harness=harness, db=creation_db, cache=cache).creator.create(
                    model=branch_model, context=context
                )
            )
            await branch_written.wait_reached()
            merge_start = asyncio.create_task(gate.block_writes(branch=Branch(name=MERGING_BRANCH, uuid=uuid4())))
            try:
                await wait_until_waiting(timeline=harness.timeline, name=MERGE_EXCLUSIVE)

                assert await merge_write_blocker.get() is None
                assert (await Branch.get_by_name(db=db, name=NEW_BRANCH)).status is BranchStatus.OPEN
            finally:
                branch_written.release()
                await asyncio.wait_for(asyncio.gather(creation, merge_start), timeout=WAIT_TIMEOUT_SECONDS)

        assert await merge_write_blocker.get() == MergeProtection(
            branch=MERGING_BRANCH, state=MergeProtectionState.MERGING, applies_schema_changes=True
        )
        harness.timeline.assert_never_overlap([CREATION_SHARE, MERGE_EXCLUSIVE])
        assert harness.timeline.acquire_sequence(prefix=f"{MERGE_LOCK}:") == [CREATION_SHARE, MERGE_EXCLUSIVE]


def _creation_harness_with(harness: CreationHarness, db: InfrahubDatabase, cache: InfrahubCache) -> CreationHarness:
    """Return a harness that writes through another database session, and shares the locks and the events of `harness`."""
    return CreationHarness(
        creator=BranchCreator(
            db=db,
            lock_registry=harness.lock_registry,
            component=InfrahubComponent(
                cache=MemoryCache(), db=db, message_bus=BusRecorder(), component_type=ComponentType.GIT_AGENT
            ),
            event_service=harness.event_service,
            workflow=WorkflowRecorder(),
            branch_status_checker=BranchStatusChecker(db=db, merge_write_blocker=MergeWriteBlocker(cache=cache)),
        ),
        event_service=harness.event_service,
        timeline=harness.timeline,
        lock_registry=harness.lock_registry,
    )


class TestBranchCreationSubmittedBeforeAMerge:
    @pytest.fixture
    def dependency_provider(self) -> Provider:
        return provider

    @pytest.fixture
    def local_locks(self) -> None:
        lock.initialize_lock(local_only=True)

    async def test_creation_submitted_before_a_merge_and_run_during_it_is_refused(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        car_person_schema: SchemaBranch,
        local_locks: None,
        dependency_provider: Provider,
    ) -> None:
        cache = MemoryCache()
        event_service = MemoryInfrahubEvent()
        component = InfrahubComponent(
            cache=cache, db=db, message_bus=BusRecorder(), component_type=ComponentType.GIT_AGENT
        )
        workflow = HoldingWorkflowExecution()
        context = InfrahubContext.init(
            branch=default_branch, account=AccountSession(account_id=str(uuid4()), auth_type=AuthType.NONE)
        )
        with (
            override_dependency(build_database, lambda singleton=True: db, dependency_provider=dependency_provider),  # noqa: ARG005
            override_dependency(build_cache, lambda: cache, dependency_provider=dependency_provider),
            override_dependency(build_event_service, lambda: event_service, dependency_provider=dependency_provider),
            override_dependency(build_component, lambda: component, dependency_provider=dependency_provider),
            override_workflow(workflow, dependency_provider=dependency_provider),
            workflow.hold() as held,
        ):
            await workflow.submit_workflow(
                workflow=BRANCH_CREATE,
                context=context,
                parameters={"model": BranchCreateModel(name=NEW_BRANCH, sync_with_git=False, origin_branch="main")},
            )
            await MergeWriteBlocker(cache=cache).set(
                branch=MERGING_BRANCH, state=MergeProtectionState.MERGING, applies_schema_changes=True
            )

            with pytest.raises(MergeInProgressError, match=f"^{re.escape(MERGE_IN_PROGRESS_TEXT)}$"):
                await workflow.run(held[0])

        assert [held_workflow.workflow for held_workflow in held] == [BRANCH_CREATE]
        await _assert_branch_was_not_created(db=db)
        assert event_service.events == []


@dataclass(frozen=True)
class BranchesBeforeAMerge:
    default_branch: Branch
    branch_names: dict[str, str]
    """The name of each branch, by what was changed in the schema since the branch was created."""


@dataclass(frozen=True)
class MergeStartCase:
    name: str
    """What was changed in the schema since the branch was created."""

    applies_schema_changes: bool


MERGE_START_CASES: list[MergeStartCase] = [
    MergeStartCase(name="no_schema_change", applies_schema_changes=False),
    MergeStartCase(name="schema_change_of_the_branch", applies_schema_changes=True),
    MergeStartCase(name="schema_change_of_the_default_branch", applies_schema_changes=True),
]


class TestWriteProtectionOfAMergeStart:
    """A merge stores in its write protection whether one of its two branches changed the schema since the branch was created."""

    @pytest.fixture(scope="class")
    async def branches(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> BranchesBeforeAMerge:
        default_branch = default_branch_scope_class
        await load_schema_file(db=db, branch=default_branch, schema_file=_widget_file([WIDGET_NAME]))
        behind_the_default_branch = await create_branch(branch_name="behind-the-default-branch", db=db)
        await load_schema_file(db=db, branch=default_branch, schema_file=_widget_file([WIDGET_NAME, WIDGET_FINISH]))
        unchanged = await create_branch(branch_name="unchanged", db=db)
        changed = await create_branch(branch_name="changed", db=db)
        await load_schema_file(
            db=db, branch=changed, schema_file=_widget_file([WIDGET_NAME, WIDGET_FINISH, WIDGET_COLOR])
        )
        return BranchesBeforeAMerge(
            default_branch=default_branch,
            branch_names={
                "no_schema_change": unchanged.name,
                "schema_change_of_the_branch": changed.name,
                "schema_change_of_the_default_branch": behind_the_default_branch.name,
            },
        )

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in MERGE_START_CASES])
    async def test_write_protection_says_whether_the_merge_applies_schema_changes(
        self, db: InfrahubDatabase, branches: BranchesBeforeAMerge, case: MergeStartCase
    ) -> None:
        branch = await Branch.get_by_name(db=db, name=branches.branch_names[case.name])
        diff_repository = await get_component_registry().get_component(DiffRepository, db=db, branch=branch)
        merge_write_blocker = MergeWriteBlocker(cache=MemoryCache())
        timeline = LockTimeline()
        gate = MergeStartGate(
            merge_write_blocker=merge_write_blocker,
            repository_import_guard=build_repository_import_guard(db=db),
            schema_changes=build_merge_schema_plan_builder(
                db=db,
                diff_repository=diff_repository,
                schema_reader=await get_component_registry().get_component(
                    DatabaseStoredSchemaReader, db=db, branch=branch
                ),
            ),
            lock_registry=RecordingLockRegistry(timeline=timeline),
            destination_branch=branches.default_branch,
        )

        await gate.block_writes(branch=branch)

        assert await merge_write_blocker.get() == MergeProtection(
            branch=branch.name,
            state=MergeProtectionState.MERGING,
            applies_schema_changes=case.applies_schema_changes,
        )
        assert timeline.acquire_sequence() == [MERGE_LOCK, MERGE_EXCLUSIVE]
        assert timeline.currently_held() == set()
