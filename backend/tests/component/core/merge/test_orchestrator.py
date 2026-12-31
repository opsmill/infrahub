from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from uuid import uuid4

import pytest

from infrahub import config, lock
from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.components import ComponentType
from infrahub.context import InfrahubContext
from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.changelog.models import NodeChangelog
from infrahub.core.constants import DiffAction, SchemaPathType
from infrahub.core.diff.coordinator import DiffCoordinator
from infrahub.core.diff.ipam_diff_parser import IpamDiffParser
from infrahub.core.diff.merger.merger import DiffMerger
from infrahub.core.diff.model.path import BranchTrackingId, EnrichedDiffRoot
from infrahub.core.diff.repository.repository import DiffRepository
from infrahub.core.diff.summary_cache import DiffSummaryCache
from infrahub.core.diff.summary_serializer import DiffSummarySerializer
from infrahub.core.initialization import create_branch
from infrahub.core.merge.application_closer import FailedMergeApplication, MergeApplicationCloser
from infrahub.core.merge.builder import build_branch_merge_orchestrator
from infrahub.core.merge.conflict_gate import RefuseEveryConflictGate
from infrahub.core.merge.failure_recoverer import RecoveryOutcome
from infrahub.core.merge.gate_validation_recorder import MergeValidationRecorder
from infrahub.core.merge.graph_merger import GraphMerger
from infrahub.core.merge.orchestrator import BranchMergeOrchestrator
from infrahub.core.merge.post_merge import PostMergeDispatcher
from infrahub.core.merge.repository_import_guard import RepositoryImportGuard
from infrahub.core.merge.rollback_handler import MergeRollbackHandler, PreMergeState
from infrahub.core.merge.schema_realigner import DestinationSchemaRealigner
from infrahub.core.merge.start_gate import MergeStartGate
from infrahub.core.merge.state_restorer import MergeStateRestorer
from infrahub.core.merge.stored_schema_reader import DatabaseStoredSchemaReader
from infrahub.core.merge.write_blocker import MergeProtection, MergeProtectionState, MergeWriteBlocker
from infrahub.core.models import HashableModelDiff, SchemaDiff
from infrahub.core.node import Node
from infrahub.core.path import SchemaPath
from infrahub.core.rebase.state_store import RebaseBranchStateStore
from infrahub.core.registry import registry
from infrahub.core.schema.constants import INTERNAL_SCHEMA_NODE_KINDS
from infrahub.core.schema_change.enums import (
    SchemaChangeApplicationStatus,
    SchemaChangeApplicationType,
    SchemaChangeStepDirection,
    SchemaChangeStepStatus,
)
from infrahub.core.schema_change.factory import build_staged_schema_change_guard
from infrahub.core.schema_change.merge_application_repository import MergeApplicationRecord
from infrahub.core.schema_change.models import SchemaChangeApplication, SchemaChangeStep
from infrahub.core.timestamp import Timestamp
from infrahub.dependencies.registry import get_component_registry
from infrahub.events.node_action import NodeMutatedEvent
from infrahub.events.schema_action import SchemaUpdatedEvent
from infrahub.exceptions import (
    GRAPH_MERGE_FAILED_REASON,
    MergeConstraintsViolatedError,
    MergeFailedError,
    MergeRefusedError,
    MergeSchemaStepFailedError,
)
from infrahub.lock import GLOBAL_SCHEMA_LOCK
from infrahub.services.component import InfrahubComponent
from infrahub.workers.dependencies import build_component, build_event_service
from tests.adapters.cache import MemoryCache
from tests.adapters.event import MemoryInfrahubEvent
from tests.adapters.log import FakeLogger
from tests.adapters.message_bus import BusRecorder
from tests.component.core.schema_change.helpers import load_schema_file
from tests.helpers.component import build_worker_component
from tests.helpers.dependency_override import override_dependency
from tests.helpers.merge_application_doubles import (
    APPLICATION_ID,
    CLOSE_MERGE_APPLICATION,
    GET_MERGE_APPLICATION,
    UNDO_MERGE_COMPLETION,
    MergeStoreCall,
    RecordingMergeApplicationStore,
)
from tests.helpers.ownership import OWNERS_FIELD, load_owner_dataset, set_owners
from tests.helpers.schema.wheeled_car import CAR_ONLY_SCHEMA, WHEELED_CAR_SCHEMA
from tests.helpers.schema_load import load_schema_on_branch, store_default_branch_schema, widget_file
from tests.unit.core.merge.helpers import RecordingBeforeMergeResultStore

from .conftest import build_recovery
from .helpers import (
    FixedMergeSchemaStepApplier,
    NoRepositoryStatusReader,
    SchemaStepApplication,
    components_of_a_merge,
    delete_branch,
    gate_result_without_a_step,
    latest_merge_application,
    orchestrator_with,
)

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Callable, Generator, Sequence

    from fast_depends import Provider

    from infrahub.core.diff.model.path import TrackingId
    from infrahub.core.diff.query.filters import EnrichedDiffQueryFilters
    from infrahub.core.ipam.model import IpamNodeDetails
    from infrahub.core.merge.schema_gate import MergeSchemaGateResult
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase
    from infrahub.events import InfrahubEvent
    from tests.adapters.lock import LockTimeline


class _ProbingGraphMerger(GraphMerger):
    """Graph merger that writes nothing, records the write protection in force while it runs and returns the result it was built with."""

    def __init__(self, merge_write_blocker: MergeWriteBlocker, gate_result: MergeSchemaGateResult) -> None:
        self._merge_write_blocker = merge_write_blocker
        self._gate_result = gate_result
        self.protection_during_merge: MergeProtection | None = None
        self.merge_ats: list[Timestamp] = []

    async def merge(self, at: Timestamp, user_id: str = "") -> MergeSchemaGateResult:
        self.protection_during_merge = await self._merge_write_blocker.get()
        self.merge_ats.append(at)
        return self._gate_result


class _RaisingGraphMerger(GraphMerger):
    """Graph merger that writes nothing and raises the error it was built with."""

    def __init__(self, error: BaseException) -> None:
        self._error = error

    async def merge(self, at: Timestamp, user_id: str = "") -> MergeSchemaGateResult:
        raise self._error


class _SchemaObservingGraphMerger(GraphMerger):
    """Graph merger that records the destination schema it would merge against, then fails."""

    def __init__(self, destination_branch: Branch) -> None:
        self._destination_branch = destination_branch
        self.destination_hash_during_merge: str | None = None
        self.destination_generics_during_merge: list[str] = []
        self.merge_at: Timestamp | None = None

    async def merge(self, at: Timestamp, user_id: str = "") -> MergeSchemaGateResult:
        self.merge_at = at
        self.destination_hash_during_merge = self._destination_branch.active_schema_hash.main
        self.destination_generics_during_merge = registry.schema.get_schema_branch(
            name=self._destination_branch.name
        ).generic_names
        raise RuntimeError("graph merge failed")


class _SignallingCache(MemoryCache):
    """Memory cache that signals the first write, such as the merge publishing its write protection."""

    def __init__(self) -> None:
        super().__init__()
        self.written = asyncio.Event()

    async def set(self, key: str, value: str, expires: int | None = None, not_exists: bool = False) -> bool | None:
        result = await super().set(key=key, value=value, expires=expires, not_exists=not_exists)
        self.written.set()
        return result


class _StaticDiffRepository(DiffRepository):
    """Serves one prebuilt diff and treats the post-merge diff bookkeeping as done."""

    def __init__(self, diff: EnrichedDiffRoot) -> None:
        self._diff = diff

    async def get_one(
        self,
        diff_branch_name: str,
        tracking_id: TrackingId | None = None,
        diff_id: str | None = None,
        filters: EnrichedDiffQueryFilters | None = None,
        include_parents: bool = True,
    ) -> EnrichedDiffRoot:
        return self._diff

    async def mark_tracking_ids_merged(self, tracking_ids: list[TrackingId]) -> None:
        pass

    async def freeze_diffs_for_branch(self, branch_name: str) -> None:
        pass


class _EmptyIpamDiffParser(IpamDiffParser):
    def __init__(self) -> None:
        pass

    async def get_changed_ipam_node_details(
        self, source_branch_name: str, target_branch_name: str
    ) -> list[IpamNodeDetails]:
        return []


class _RaisingIpamDiffParser(IpamDiffParser):
    """Raises the error it was built with, at a moment of the merge that follows the graph merge."""

    def __init__(self, error: BaseException) -> None:
        self._error = error

    async def get_changed_ipam_node_details(
        self, source_branch_name: str, target_branch_name: str
    ) -> list[IpamNodeDetails]:
        raise self._error


class _RecordingRollbackHandler(MergeRollbackHandler):
    """Rolls nothing back, and closes the application of the merge as the rollback handler does for the outcome it was built with."""

    def __init__(self, application_closer: MergeApplicationCloser, rolled_back: bool = True) -> None:
        self.application_closer = application_closer
        self.calls = 0
        self.rolled_back = rolled_back
        self.pre_merge_states: list[PreMergeState] = []
        self.step_timestamps: list[list[Timestamp]] = []
        """The step timestamps of each rollback."""

    async def rollback(
        self,
        *,
        step_timestamps: Sequence[Timestamp],
        pre_merge_state: PreMergeState,
        application: FailedMergeApplication | None,
        user_id: str,
    ) -> bool:
        self.calls += 1
        self.pre_merge_states.append(pre_merge_state)
        self.step_timestamps.append(list(step_timestamps))
        if application is not None:
            await self.application_closer.close(
                application=application.record,
                status=application.reverted_status if self.rolled_back else SchemaChangeApplicationStatus.FAILED,
                error=application.reverted_error if self.rolled_back else application.failed_error,
                user_id=user_id,
            )
        return self.rolled_back


class _RecordingPostMergeDispatcher(PostMergeDispatcher):
    def __init__(self, steps: list[str]) -> None:
        self._steps = steps
        self.dispatched_node_events: list[Sequence[tuple[DiffAction, NodeChangelog]]] = []
        self.dispatched_schema_changes: list[tuple[SchemaDiff | None, str | None]] = []
        """The schema difference and the schema hash of each dispatch."""

    async def run_follow_ups(
        self,
        *,
        branch: Branch,
        context: InfrahubContext,
        proposed_change_id: str | None,
        ipam_node_details: list[IpamNodeDetails] | None,
        merge_diff_cache_key: str | None = None,
    ) -> None:
        self._steps.append("follow_ups")

    async def dispatch_events(
        self,
        *,
        branch: Branch,
        proposed_change_id: str | None,
        node_events: Sequence[tuple[DiffAction, NodeChangelog]],
        context: InfrahubContext,
        schema_diff: SchemaDiff | None = None,
        schema_hash: str | None = None,
    ) -> None:
        self._steps.append("dispatch_events")
        self.dispatched_node_events.append(node_events)
        self.dispatched_schema_changes.append((schema_diff, schema_hash))


class _ProbingChangelogCollector:
    """Collector that records the write protection in force when it is asked to collect."""

    def __init__(self, merge_write_blocker: MergeWriteBlocker, steps: list[str]) -> None:
        self._merge_write_blocker = merge_write_blocker
        self._steps = steps
        self.protection_during_collect: MergeProtection | None = None
        self.events = [
            (
                DiffAction.UPDATED,
                NodeChangelog(node_id=str(uuid4()), node_kind="TestCar", display_label="volt #444444"),
            )
        ]

    async def collect_changelogs(self) -> Sequence[tuple[DiffAction, NodeChangelog]]:
        self._steps.append("collect_changelogs")
        self.protection_during_collect = await self._merge_write_blocker.get()
        return self.events


class _RaisingChangelogCollector:
    async def collect_changelogs(self) -> Sequence[tuple[DiffAction, NodeChangelog]]:
        raise RuntimeError("changelog collection failed")


class _RecordingCollectorFactory:
    """Hands out one collector and records the diff and branches it was asked to collect for."""

    def __init__(self, collector: _ProbingChangelogCollector | _RaisingChangelogCollector) -> None:
        self._collector = collector
        self.diff: EnrichedDiffRoot | None = None
        self.branch: Branch | None = None

    def __call__(
        self, *, diff: EnrichedDiffRoot, db: InfrahubDatabase, branch: Branch, merge_at: Timestamp
    ) -> _ProbingChangelogCollector | _RaisingChangelogCollector:
        self.diff = diff
        self.branch = branch
        return self._collector


def _diff_root(source_branch: Branch, destination_branch: Branch) -> EnrichedDiffRoot:
    now = Timestamp()
    return EnrichedDiffRoot(
        base_branch_name=destination_branch.name,
        diff_branch_name=source_branch.name,
        from_time=now,
        to_time=now,
        uuid=str(uuid4()),
        tracking_id=BranchTrackingId(name=source_branch.name),
    )


def _context(default_branch: Branch, account_id: str | None = None) -> InfrahubContext:
    return InfrahubContext.init(
        branch=default_branch,
        account=AccountSession(account_id=account_id or str(uuid4()), auth_type=AuthType.NONE),
    )


class _Harness:
    """A merge orchestrator whose collaborators write nothing and record what they were asked."""

    def __init__(
        self,
        db: InfrahubDatabase,
        source_branch: Branch,
        destination_branch: Branch,
        collector: _ProbingChangelogCollector | _RaisingChangelogCollector,
        merge_write_blocker: MergeWriteBlocker,
        cache: MemoryCache,
        steps: list[str],
        graph_merger: GraphMerger | None = None,
        ipam_diff_parser: IpamDiffParser | None = None,
        application_id: str | None = None,
        schema_step_applier: FixedMergeSchemaStepApplier | None = None,
        merge_applications: RecordingMergeApplicationStore | None = None,
        rolled_back: bool = True,
    ) -> None:
        self.merge_write_blocker = merge_write_blocker
        self.steps = steps
        self.gate_result = gate_result_without_a_step(
            source_branch=source_branch, destination_branch=destination_branch, application_id=application_id
        )
        self.graph_merger = graph_merger or _ProbingGraphMerger(
            merge_write_blocker=merge_write_blocker, gate_result=self.gate_result
        )
        self.schema_step_applier = schema_step_applier or FixedMergeSchemaStepApplier()
        self.merge_applications = merge_applications or RecordingMergeApplicationStore(order=[])
        self.rollback_handler = _RecordingRollbackHandler(
            application_closer=MergeApplicationCloser(merge_applications=self.merge_applications),
            rolled_back=rolled_back,
        )
        self.post_merge_dispatcher = _RecordingPostMergeDispatcher(steps=self.steps)
        self.collector_factory = _RecordingCollectorFactory(collector=collector)
        self.diff = _diff_root(source_branch=source_branch, destination_branch=destination_branch)
        serializer = DiffSummarySerializer()
        self.orchestrator = BranchMergeOrchestrator(
            db=db,
            source_branch=source_branch,
            destination_branch=destination_branch,
            graph_merger=self.graph_merger,
            schema_step_applier=self.schema_step_applier,
            merge_applications=self.merge_applications,
            schema_manager=registry.schema,
            rollback_handler=self.rollback_handler,
            post_merge_dispatcher=self.post_merge_dispatcher,
            merge_write_blocker=merge_write_blocker,
            merge_start_gate=MergeStartGate(
                merge_write_blocker=merge_write_blocker,
                repository_import_guard=RepositoryImportGuard(status_reader=NoRepositoryStatusReader()),
                lock_registry=lock.registry,
            ),
            staged_change_guard=build_staged_schema_change_guard(db=db),
            ipam_diff_parser=ipam_diff_parser or _EmptyIpamDiffParser(),
            diff_repository=_StaticDiffRepository(diff=self.diff),
            diff_serializer=serializer,
            diff_summary_cache=DiffSummaryCache(cache=cache, serializer=serializer, key_namespace="branch_merge"),
            changelog_collector_factory=self.collector_factory,
        )


async def _with_rollback_handler(
    *, db: InfrahubDatabase, harness: _Harness, source_branch: Branch, default_branch: Branch
) -> BranchMergeOrchestrator:
    """Return the orchestrator of the harness with the rollback handler that reverts the graph and saves the branch."""
    return orchestrator_with(
        harness.orchestrator,
        rollback_handler=MergeRollbackHandler(
            target_branch=default_branch,
            graph_reverter=await get_component_registry().get_component(DiffMerger, db=db, branch=source_branch),
            schema_manager=registry.schema,
            schema_realigner=DestinationSchemaRealigner(
                db=db, schema_reader=DatabaseStoredSchemaReader(db=db, schema_manager=registry.schema)
            ),
            application_closer=MergeApplicationCloser(merge_applications=harness.merge_applications),
            state_restorer=MergeStateRestorer(
                db=db,
                source_branch=source_branch,
                merge_write_blocker=harness.merge_write_blocker,
                logger=FakeLogger(),
            ),
        ),
    )


@pytest.fixture
async def held_graph_lock() -> AsyncGenerator[asyncio.Event]:
    """Hold the global graph lock from another task until the test sets the yielded event, or until teardown."""
    graph_lock_held = asyncio.Event()
    release_graph_lock = asyncio.Event()

    async def hold_graph_lock() -> None:
        async with lock.registry.global_graph_lock():
            graph_lock_held.set()
            await release_graph_lock.wait()

    holder_task = asyncio.create_task(hold_graph_lock())
    await asyncio.wait_for(graph_lock_held.wait(), timeout=30)
    yield release_graph_lock
    release_graph_lock.set()
    await holder_task


@pytest.fixture
async def source_branch(db: InfrahubDatabase, default_branch_scope_class: Branch) -> AsyncGenerator[Branch]:
    """The branch `feature` to merge, deleted after the test so that the next test of the class creates it again."""
    branch = await create_branch(branch_name="feature", db=db)
    yield branch
    await delete_branch(db=db, branch_name=branch.name)


@pytest.fixture
def full_regeneration_after_merge() -> Generator[None]:
    """Skip the diff summary capture; the merge diff here carries no nodes to summarize."""
    original = config.SETTINGS.main.selective_execution_after_merge
    config.SETTINGS.main.selective_execution_after_merge = False
    yield
    config.SETTINGS.main.selective_execution_after_merge = original


class TestMergeChangelogCollection:
    """The node changelogs of a merge are collected once it is committed and writes are allowed again."""

    async def test_collects_once_write_protection_is_lifted(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        car_person_schema_scope_class: SchemaBranch,
        source_branch: Branch,
        full_regeneration_after_merge: None,
    ) -> None:
        cache = MemoryCache()
        merge_write_blocker = MergeWriteBlocker(cache=cache)
        steps: list[str] = []
        collector = _ProbingChangelogCollector(merge_write_blocker=merge_write_blocker, steps=steps)
        harness = _Harness(
            db=db,
            source_branch=source_branch,
            destination_branch=default_branch_scope_class,
            collector=collector,
            merge_write_blocker=merge_write_blocker,
            cache=cache,
            steps=steps,
        )

        await harness.orchestrator.merge(context=_context(default_branch_scope_class))

        # The graph merge ran under protection, and the collection ran after it was lifted.
        assert isinstance(harness.graph_merger, _ProbingGraphMerger)
        assert harness.graph_merger.protection_during_merge == MergeProtection(
            branch=source_branch.name, state=MergeProtectionState.MERGING
        )
        assert collector.protection_during_collect is None
        assert harness.steps == ["collect_changelogs", "follow_ups", "dispatch_events"]

        assert harness.collector_factory.diff is harness.diff
        assert harness.collector_factory.branch is default_branch_scope_class
        assert harness.post_merge_dispatcher.dispatched_node_events == [collector.events]
        assert harness.rollback_handler.calls == 0
        assert source_branch.status == BranchStatus.MERGED

    async def test_collection_failure_propagates_but_branch_is_merged(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        car_person_schema_scope_class: SchemaBranch,
        source_branch: Branch,
        full_regeneration_after_merge: None,
    ) -> None:
        cache = MemoryCache()
        merge_write_blocker = MergeWriteBlocker(cache=cache)
        harness = _Harness(
            db=db,
            source_branch=source_branch,
            destination_branch=default_branch_scope_class,
            collector=_RaisingChangelogCollector(),
            merge_write_blocker=merge_write_blocker,
            cache=cache,
            steps=[],
        )

        with pytest.raises(RuntimeError, match="changelog collection failed"):
            await harness.orchestrator.merge(context=_context(default_branch_scope_class))

        # Collection occurs after the point of no return, so it does not roll the merge back. It does
        # stop subsequent post-merge work, ensuring the failed flow remains visible and retryable.
        assert harness.rollback_handler.calls == 0
        assert source_branch.status == BranchStatus.MERGED
        assert await merge_write_blocker.get() is None
        assert harness.steps == []
        assert harness.post_merge_dispatcher.dispatched_node_events == []


class TestMergeFailingBeforeTheCapture:
    async def test_lifts_the_write_protection_without_a_rollback(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        car_person_schema_scope_class: SchemaBranch,
        source_branch: Branch,
        held_graph_lock: asyncio.Event,
    ) -> None:
        """A merge cancelled while it waits for the graph lock wrote nothing, so it only lifts the write protection."""
        cache = _SignallingCache()
        merge_write_blocker = MergeWriteBlocker(cache=cache)
        harness = _Harness(
            db=db,
            source_branch=source_branch,
            destination_branch=default_branch_scope_class,
            collector=_RaisingChangelogCollector(),
            merge_write_blocker=merge_write_blocker,
            cache=cache,
            steps=[],
        )

        merge_task = asyncio.create_task(harness.orchestrator.merge(context=_context(default_branch_scope_class)))
        await asyncio.wait_for(cache.written.wait(), timeout=30)
        merge_task.cancel()

        with pytest.raises(asyncio.CancelledError, match=r"^$"):
            await merge_task

        assert await merge_write_blocker.get() is None
        assert harness.rollback_handler.calls == 0


class TestMergeOfABranchWhoseRebaseStarted:
    async def test_merge_is_refused_before_the_graph_merge_and_the_rebase_keeps_its_state(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        car_person_schema_scope_class: SchemaBranch,
        source_branch: Branch,
    ) -> None:
        """The rebase starts after the merge read the branch, so only the database holds its start time."""
        rebased_branch = await Branch.get_by_name(db=db, name=source_branch.name)
        await RebaseBranchStateStore(db=db, branch_registry=registry).start(branch=rebased_branch, at=Timestamp())
        cache = MemoryCache()
        merge_write_blocker = MergeWriteBlocker(cache=cache)
        merge_applications = RecordingMergeApplicationStore(order=[])
        harness = _Harness(
            db=db,
            source_branch=source_branch,
            destination_branch=default_branch_scope_class,
            collector=_RaisingChangelogCollector(),
            merge_write_blocker=merge_write_blocker,
            cache=cache,
            steps=[],
            graph_merger=_RaisingGraphMerger(error=AssertionError("The graph merge ran")),
            merge_applications=merge_applications,
        )
        orchestrator = await _with_rollback_handler(
            db=db, harness=harness, source_branch=source_branch, default_branch=default_branch_scope_class
        )

        with pytest.raises(
            MergeRefusedError,
            match=(
                r"^A rebase of branch 'feature' is running, or it stopped and Infrahub has not ended it yet\. "
                r"Request the merge again once the rebase has ended\.$"
            ),
        ):
            await orchestrator.merge(context=_context(default_branch_scope_class))

        stored = await Branch.get_by_name(db=db, name=source_branch.name)
        assert stored.status == BranchStatus.NEED_REBASE
        assert stored.status_before_rebase == BranchStatus.OPEN
        assert stored.rebase_started_at == rebased_branch.rebase_started_at
        assert stored.branched_from == rebased_branch.branched_from
        assert await merge_write_blocker.get() is None


class TestMergeAfterAConcurrentSchemaLoad:
    """A schema load on main can commit while the merge waits for the graph lock, unseen by this worker's cache."""

    async def test_merge_works_against_the_schema_committed_while_it_waited(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        register_core_schema_db: None,
    ) -> None:
        await load_schema_on_branch(db=db, branch=default_branch, schema=CAR_ONLY_SCHEMA)
        source_branch = await create_branch(branch_name="feature", db=db)
        cached_main = await Branch.get_by_name(db=db, name=default_branch.name)
        cached_main_schema = registry.schema.get_schema_branch(name=default_branch.name).duplicate()

        await load_schema_on_branch(db=db, branch=default_branch, schema=WHEELED_CAR_SCHEMA)
        main_after_load = await Branch.get_by_name(db=db, name=default_branch.name)
        hash_of_committed_load = main_after_load.active_schema_hash.main
        assert hash_of_committed_load != cached_main.active_schema_hash.main
        assert main_after_load.schema_changed_at != cached_main.schema_changed_at

        # This worker has not refreshed since the load committed
        registry.schema.set_schema_branch(name=default_branch.name, schema=cached_main_schema)
        registry.branch[default_branch.name] = cached_main
        cached_generics = registry.schema.get_schema_branch(name=default_branch.name).generic_names
        assert {name for name in cached_generics if name.startswith("Test")} == set()

        cache = MemoryCache()
        merge_write_blocker = MergeWriteBlocker(cache=cache)
        graph_merger = _SchemaObservingGraphMerger(destination_branch=cached_main)
        harness = _Harness(
            db=db,
            source_branch=source_branch,
            destination_branch=cached_main,
            collector=_RaisingChangelogCollector(),
            merge_write_blocker=merge_write_blocker,
            cache=cache,
            steps=[],
            graph_merger=graph_merger,
        )

        with pytest.raises(RuntimeError, match=r"^graph merge failed$"):
            await harness.orchestrator.merge(context=_context(default_branch))

        assert graph_merger.destination_hash_during_merge == hash_of_committed_load
        assert {name for name in graph_merger.destination_generics_during_merge if name.startswith("Test")} == {
            "TestWheeled"
        }
        assert len(harness.rollback_handler.pre_merge_states) == 1
        pre_merge_state = harness.rollback_handler.pre_merge_states[0]
        assert pre_merge_state.target_schema_changed_at == main_after_load.schema_changed_at
        assert cached_main.schema_changed_at == main_after_load.schema_changed_at
        stored_source = await Branch.get_by_name(db=db, name=source_branch.name)
        assert stored_source.pre_merge_destination_schema_changed_at == main_after_load.schema_changed_at

    async def test_merge_start_is_stamped_after_a_schema_load_committed_while_it_waited(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        register_core_schema_db: None,
        held_graph_lock: asyncio.Event,
    ) -> None:
        """A schema load that commits while the merge waits for the graph lock must stay out of the rollback range."""
        await load_schema_on_branch(db=db, branch=default_branch, schema=CAR_ONLY_SCHEMA)
        source_branch = await create_branch(branch_name="feature", db=db)
        cached_main = await Branch.get_by_name(db=db, name=default_branch.name)

        cache = _SignallingCache()
        merge_write_blocker = MergeWriteBlocker(cache=cache)
        graph_merger = _SchemaObservingGraphMerger(destination_branch=cached_main)
        harness = _Harness(
            db=db,
            source_branch=source_branch,
            destination_branch=cached_main,
            collector=_RaisingChangelogCollector(),
            merge_write_blocker=merge_write_blocker,
            cache=cache,
            steps=[],
            graph_merger=graph_merger,
        )

        merge_task = asyncio.create_task(harness.orchestrator.merge(context=_context(default_branch)))
        await asyncio.wait_for(cache.written.wait(), timeout=30)
        async with db.start_session() as load_db:
            await load_schema_on_branch(db=load_db, branch=default_branch, schema=WHEELED_CAR_SCHEMA)
            main_after_load = await Branch.get_by_name(db=load_db, name=default_branch.name)
        held_graph_lock.set()

        with pytest.raises(RuntimeError, match=r"^graph merge failed$"):
            await merge_task

        assert graph_merger.merge_at is not None
        assert main_after_load.schema_changed_at is not None
        assert graph_merger.merge_at > Timestamp(main_after_load.schema_changed_at)


NODE_VALUE = "SN-48213"
USER_ID = "4d0c7e2a-6b19-4f3e-8a52-c1d9e7f30b64"
DATABASE_MESSAGE = "Neo.ClientError.Statement.SyntaxError at bolt://database:7687"
FIRST_STEP_AT = "2026-12-07T10:00:00.000001Z"
SECOND_STEP_AT = "2026-12-07T10:00:00.000002Z"
RECORD_AT = "2026-12-07T10:00:00.000000Z"
MERGE_FAILED_TEXT = (
    "Failed to merge branch 'feature'. The merge was rolled back and the default branch is unchanged. Fix the cause "
    "and merge again."
)
STEP_FAILED_TEXT = (
    "Failed to merge branch 'feature': the schema revision 'testcar_color_add' (version 2) failed in the "
    "migration node.attribute.add on schema/TestCar/color. The merge was rolled back and the default branch is "
    "unchanged. Fix the cause and merge again."
)
STEP_FAILED_NOT_ROLLED_BACK_TEXT = (
    "Failed to merge branch 'feature': the schema revision 'testcar_color_add' (version 2) failed in the "
    "migration node.attribute.add on schema/TestCar/color. The merge could not be rolled back. An administrator "
    "runs `infrahub recover merge`, or `infrahub recover merge --force` when it finds nothing to recover."
)
GRAPH_MERGE_FAILED_TEXT = (
    "Failed to merge branch 'feature': the merge of the branch's data failed, and the task log of the merge holds "
    "its error. The merge was rolled back and the default branch is unchanged. Fix the cause and merge again."
)
MERGE_FAILED_NOT_ROLLED_BACK_TEXT = (
    "Failed to merge branch 'feature'. The merge could not be rolled back. An administrator runs "
    "`infrahub recover merge`, or `infrahub recover merge --force` when it finds nothing to recover."
)
CONSTRAINT_REFUSAL_TEXT = (
    "Cannot merge because data constraints failed. "
    "Review the pre-merge schema checks on the source branch for details you have permission to view."
)
SCHEMA_CHANGE_REFUSAL_TEXT = "Schema revision 'testcar_color_add' (version 2): refused"


def _stored_application(
    status: SchemaChangeApplicationStatus, step_ats: Sequence[str | None] = ()
) -> MergeApplicationRecord:
    """Return the application of the merge of the branch `feature` as the store holds it, with one step for each `step_ats`."""
    return MergeApplicationRecord(
        application=SchemaChangeApplication(
            uuid=APPLICATION_ID,
            target_branch="main",
            application_type=SchemaChangeApplicationType.MERGE,
            status=status,
            at=RECORD_AT,
            created_at=RECORD_AT,
            created_by="account-1",
            updated_at=RECORD_AT,
            updated_by="account-1",
            source_branch="feature",
        ),
        steps=tuple(
            SchemaChangeStep(
                uuid=f"step-{position}",
                position=position,
                direction=SchemaChangeStepDirection.BRANCH_ON_DEFAULT,
                status=SchemaChangeStepStatus.WAITING if step_at is None else SchemaChangeStepStatus.APPLIED,
                summary=f"schema_change_{position}",
                source_schema_change_id=f"schema-change-{position}",
                left_out_operations=(),
                created_at=RECORD_AT,
                updated_at=RECORD_AT,
                at=step_at,
            )
            for position, step_at in enumerate(step_ats)
        ),
    )


def _step_failure() -> MergeSchemaStepFailedError:
    return MergeSchemaStepFailedError(
        schema_change_summary="testcar_color_add",
        version=2,
        failed_part="the migration node.attribute.add",
        schema_path=SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind="TestCar", field_name="color"),
        step_timestamps=[Timestamp(FIRST_STEP_AT), Timestamp(SECOND_STEP_AT)],
    )


def _graph_merge_failure() -> MergeFailedError:
    return MergeFailedError(branch_name="feature", reason=GRAPH_MERGE_FAILED_REASON)


def _constraint_refusal() -> MergeConstraintsViolatedError:
    return MergeConstraintsViolatedError(result_stored=True)


@dataclass(frozen=True)
class FailedMergeRecordsCase:
    name: str
    stored_status: SchemaChangeApplicationStatus
    stored_step_ats: tuple[str | None, ...]
    expected_step_timestamps: list[str]
    """The step timestamps that the rollback receives."""

    expected_record_writes: list[MergeStoreCall]
    """What the merge writes to the store after the rollback."""

    expected_message: str
    """The text of the error that the merge raises."""

    graph_merge_error: Callable[[], BaseException] | None = None
    step_error: Callable[[], BaseException] | None = None
    ipam_error: Callable[[], BaseException] | None = None
    rolled_back: bool = True
    raised_as_it_is: bool = False
    """Whether the merge raises the error itself, rather than a merge failure that the error caused."""


def _close(status: SchemaChangeApplicationStatus, error: str) -> MergeStoreCall:
    return MergeStoreCall(
        method=CLOSE_MERGE_APPLICATION,
        arguments={"application_id": APPLICATION_ID, "status": status, "error": error, "user_id": USER_ID},
    )


FAILED_MERGE_RECORDS_CASES: list[FailedMergeRecordsCase] = [
    FailedMergeRecordsCase(
        name="failed_step_gives_its_timestamps_and_its_reason",
        expected_message=STEP_FAILED_TEXT,
        stored_status=SchemaChangeApplicationStatus.RUNNING,
        stored_step_ats=(FIRST_STEP_AT, None),
        step_error=_step_failure,
        expected_step_timestamps=[FIRST_STEP_AT, SECOND_STEP_AT],
        expected_record_writes=[_close(SchemaChangeApplicationStatus.ROLLED_BACK, STEP_FAILED_TEXT)],
    ),
    FailedMergeRecordsCase(
        name="error_with_no_step_timestamp_takes_them_from_the_stored_steps",
        expected_message=MERGE_FAILED_TEXT,
        stored_status=SchemaChangeApplicationStatus.RUNNING,
        stored_step_ats=(FIRST_STEP_AT, SECOND_STEP_AT, None),
        step_error=lambda: RuntimeError(f"Unable to convert the value '{NODE_VALUE}': {DATABASE_MESSAGE}"),
        expected_step_timestamps=[FIRST_STEP_AT, SECOND_STEP_AT],
        expected_record_writes=[_close(SchemaChangeApplicationStatus.ROLLED_BACK, MERGE_FAILED_TEXT)],
    ),
    FailedMergeRecordsCase(
        name="cancellation_during_the_steps_takes_them_from_the_stored_steps",
        raised_as_it_is=True,
        expected_message="",
        stored_status=SchemaChangeApplicationStatus.RUNNING,
        stored_step_ats=(FIRST_STEP_AT, None),
        step_error=asyncio.CancelledError,
        expected_step_timestamps=[FIRST_STEP_AT],
        expected_record_writes=[_close(SchemaChangeApplicationStatus.ROLLED_BACK, MERGE_FAILED_TEXT)],
    ),
    FailedMergeRecordsCase(
        name="failed_graph_merge_closes_the_application_that_the_checks_stored",
        expected_message=GRAPH_MERGE_FAILED_TEXT,
        stored_status=SchemaChangeApplicationStatus.RUNNING,
        stored_step_ats=(None, None),
        graph_merge_error=_graph_merge_failure,
        expected_step_timestamps=[],
        expected_record_writes=[_close(SchemaChangeApplicationStatus.ROLLED_BACK, GRAPH_MERGE_FAILED_TEXT)],
    ),
    FailedMergeRecordsCase(
        name="constraint_refusal_stores_the_error_on_the_application",
        raised_as_it_is=True,
        expected_message=CONSTRAINT_REFUSAL_TEXT,
        stored_status=SchemaChangeApplicationStatus.RUNNING,
        stored_step_ats=(None,),
        graph_merge_error=_constraint_refusal,
        expected_step_timestamps=[],
        expected_record_writes=[_close(SchemaChangeApplicationStatus.REFUSED, CONSTRAINT_REFUSAL_TEXT)],
    ),
    FailedMergeRecordsCase(
        name="error_that_is_not_a_refusal_after_the_checks_of_the_schema_changes_closes_the_application_as_rolled_back",
        raised_as_it_is=True,
        expected_message=DATABASE_MESSAGE,
        stored_status=SchemaChangeApplicationStatus.RUNNING,
        stored_step_ats=(None,),
        graph_merge_error=lambda: RuntimeError(DATABASE_MESSAGE),
        expected_step_timestamps=[],
        expected_record_writes=[_close(SchemaChangeApplicationStatus.ROLLED_BACK, MERGE_FAILED_TEXT)],
    ),
    FailedMergeRecordsCase(
        name="error_that_is_not_a_refusal_after_the_checks_of_the_schema_changes_and_not_rolled_back_leaves_the_application_failed",
        raised_as_it_is=True,
        expected_message=DATABASE_MESSAGE,
        stored_status=SchemaChangeApplicationStatus.RUNNING,
        stored_step_ats=(None,),
        graph_merge_error=lambda: RuntimeError(DATABASE_MESSAGE),
        rolled_back=False,
        expected_step_timestamps=[],
        expected_record_writes=[_close(SchemaChangeApplicationStatus.FAILED, MERGE_FAILED_NOT_ROLLED_BACK_TEXT)],
    ),
    FailedMergeRecordsCase(
        name="application_that_the_checks_refused_is_left_as_it_is",
        raised_as_it_is=True,
        expected_message=SCHEMA_CHANGE_REFUSAL_TEXT,
        stored_status=SchemaChangeApplicationStatus.REFUSED,
        stored_step_ats=(None,),
        graph_merge_error=lambda: MergeRefusedError(SCHEMA_CHANGE_REFUSAL_TEXT),
        expected_step_timestamps=[],
        expected_record_writes=[],
    ),
    FailedMergeRecordsCase(
        name="rollback_that_did_not_complete_leaves_the_application_failed",
        expected_message=STEP_FAILED_NOT_ROLLED_BACK_TEXT,
        stored_status=SchemaChangeApplicationStatus.RUNNING,
        stored_step_ats=(FIRST_STEP_AT, SECOND_STEP_AT),
        step_error=_step_failure,
        rolled_back=False,
        expected_step_timestamps=[FIRST_STEP_AT, SECOND_STEP_AT],
        expected_record_writes=[_close(SchemaChangeApplicationStatus.FAILED, STEP_FAILED_NOT_ROLLED_BACK_TEXT)],
    ),
    FailedMergeRecordsCase(
        name="failure_after_the_completion_removes_the_schema_changes_written_on_the_default_branch",
        expected_message=MERGE_FAILED_TEXT,
        stored_status=SchemaChangeApplicationStatus.APPLIED,
        stored_step_ats=(FIRST_STEP_AT, SECOND_STEP_AT),
        ipam_error=lambda: RuntimeError(DATABASE_MESSAGE),
        expected_step_timestamps=[FIRST_STEP_AT, SECOND_STEP_AT],
        expected_record_writes=[
            MergeStoreCall(method=UNDO_MERGE_COMPLETION, arguments={"application_id": APPLICATION_ID}),
            _close(SchemaChangeApplicationStatus.ROLLED_BACK, MERGE_FAILED_TEXT),
        ],
    ),
]


@dataclass(frozen=True)
class UnreadApplicationCase:
    name: str
    expected_message: str
    """The text of the error that the merge raises."""

    application_id: str | None = APPLICATION_ID
    """The application that the checks before the graph merge stored."""

    graph_merge_error: Callable[[], BaseException] | None = None
    step_error: Callable[[], BaseException] | None = None
    ipam_error: Callable[[], BaseException] | None = None
    raised_as_it_is: bool = False
    """Whether the merge raises the error itself, rather than a merge failure that the error caused."""


UNREAD_APPLICATION_AFTER_A_STEP_MAY_HAVE_STARTED_CASES: list[UnreadApplicationCase] = [
    UnreadApplicationCase(
        name="failed_step_with_its_timestamps",
        expected_message=STEP_FAILED_NOT_ROLLED_BACK_TEXT,
        step_error=_step_failure,
    ),
    UnreadApplicationCase(
        name="failure_after_the_steps_with_no_step_timestamp",
        expected_message=MERGE_FAILED_NOT_ROLLED_BACK_TEXT,
        ipam_error=lambda: RuntimeError(DATABASE_MESSAGE),
    ),
]

UNREAD_APPLICATION_BEFORE_ANY_STEP_CASES: list[UnreadApplicationCase] = [
    UnreadApplicationCase(
        name="refusal_of_the_constraints_after_the_checks_stored_the_application",
        raised_as_it_is=True,
        expected_message=CONSTRAINT_REFUSAL_TEXT,
        graph_merge_error=_constraint_refusal,
    ),
    UnreadApplicationCase(
        name="failed_graph_merge",
        expected_message=GRAPH_MERGE_FAILED_TEXT,
        graph_merge_error=_graph_merge_failure,
    ),
    UnreadApplicationCase(
        name="failure_after_the_graph_merge_of_a_merge_with_no_step",
        expected_message=MERGE_FAILED_TEXT,
        application_id=None,
        ipam_error=lambda: RuntimeError(DATABASE_MESSAGE),
    ),
]


class TestRecordsOfAFailedMerge:
    """What the rollback of a merge receives, and what the merge writes to its application, when the merge fails."""

    def _harness(
        self,
        db: InfrahubDatabase,
        source_branch: Branch,
        default_branch: Branch,
        merge_applications: RecordingMergeApplicationStore,
        graph_merge_error: BaseException | None = None,
        step_error: BaseException | None = None,
        ipam_error: BaseException | None = None,
        rolled_back: bool = True,
        application_id: str | None = APPLICATION_ID,
    ) -> _Harness:
        cache = MemoryCache()
        merge_write_blocker = MergeWriteBlocker(cache=cache)
        steps: list[str] = []
        return _Harness(
            db=db,
            source_branch=source_branch,
            destination_branch=default_branch,
            collector=_ProbingChangelogCollector(merge_write_blocker=merge_write_blocker, steps=steps),
            merge_write_blocker=merge_write_blocker,
            cache=cache,
            steps=steps,
            graph_merger=_RaisingGraphMerger(error=graph_merge_error) if graph_merge_error is not None else None,
            ipam_diff_parser=_RaisingIpamDiffParser(error=ipam_error) if ipam_error is not None else None,
            application_id=application_id,
            schema_step_applier=FixedMergeSchemaStepApplier(error=step_error),
            merge_applications=merge_applications,
            rolled_back=rolled_back,
        )

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in FAILED_MERGE_RECORDS_CASES])
    async def test_rollback_covers_the_steps_that_started_and_the_application_is_closed(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        car_person_schema_scope_class: SchemaBranch,
        source_branch: Branch,
        full_regeneration_after_merge: None,
        case: FailedMergeRecordsCase,
    ) -> None:
        merge_applications = RecordingMergeApplicationStore(order=[])
        merge_applications.stored_application = _stored_application(
            status=case.stored_status, step_ats=case.stored_step_ats
        )
        errors = [
            build_error() if build_error is not None else None
            for build_error in (case.graph_merge_error, case.step_error, case.ipam_error)
        ]
        raised_error = next(error for error in errors if error is not None)
        harness = self._harness(
            db=db,
            source_branch=source_branch,
            default_branch=default_branch_scope_class,
            merge_applications=merge_applications,
            graph_merge_error=errors[0],
            step_error=errors[1],
            ipam_error=errors[2],
            rolled_back=case.rolled_back,
        )
        context = _context(default_branch_scope_class, account_id=USER_ID)

        with pytest.raises(BaseException, match=f"^{re.escape(case.expected_message)}$") as raised:
            await harness.orchestrator.merge(context=context)

        if case.raised_as_it_is:
            assert raised.value is raised_error
        else:
            assert isinstance(raised.value, MergeFailedError)
            assert raised.value.__cause__ is raised_error
        assert harness.rollback_handler.calls == 1
        assert [
            [timestamp.to_string() for timestamp in step_timestamps]
            for step_timestamps in harness.rollback_handler.step_timestamps
        ] == [case.expected_step_timestamps]
        merge_at = harness.rollback_handler.pre_merge_states[0].captured_at
        assert merge_applications.calls == [
            MergeStoreCall(method=GET_MERGE_APPLICATION, arguments={"branch": "feature", "merge_at": merge_at}),
            *case.expected_record_writes,
        ]
        for write in case.expected_record_writes:
            assert NODE_VALUE not in str(write.arguments.get("error", ""))
        stored_branch_status = (await Branch.get_by_name(db=db, name=source_branch.name)).status
        assert (stored_branch_status is BranchStatus.MERGE_FAILED) is not case.rolled_back
        assert harness.steps == []
        assert harness.post_merge_dispatcher.dispatched_node_events == []

    @pytest.mark.parametrize(
        "case", [pytest.param(case, id=case.name) for case in UNREAD_APPLICATION_AFTER_A_STEP_MAY_HAVE_STARTED_CASES]
    )
    async def test_merge_whose_application_cannot_be_read_after_a_step_may_have_started_is_left_failed(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        car_person_schema_scope_class: SchemaBranch,
        source_branch: Branch,
        full_regeneration_after_merge: None,
        case: UnreadApplicationCase,
    ) -> None:
        merge_applications = RecordingMergeApplicationStore(order=[])
        merge_applications.read_error = RuntimeError(DATABASE_MESSAGE)
        step_error = case.step_error() if case.step_error is not None else None
        ipam_error = case.ipam_error() if case.ipam_error is not None else None
        harness = self._harness(
            db=db,
            source_branch=source_branch,
            default_branch=default_branch_scope_class,
            merge_applications=merge_applications,
            step_error=step_error,
            ipam_error=ipam_error,
            application_id=case.application_id,
        )

        with pytest.raises(MergeFailedError, match=f"^{re.escape(case.expected_message)}$") as raised:
            await harness.orchestrator.merge(context=_context(default_branch_scope_class))

        assert raised.value.__cause__ is (step_error or ipam_error)
        assert harness.rollback_handler.calls == 0
        assert [call.method for call in merge_applications.calls] == [GET_MERGE_APPLICATION]
        assert (await Branch.get_by_name(db=db, name=source_branch.name)).status is BranchStatus.MERGE_FAILED
        assert await harness.merge_write_blocker.get() == MergeProtection(
            branch=source_branch.name, state=MergeProtectionState.MERGE_FAILED
        )

    @pytest.mark.parametrize(
        "case", [pytest.param(case, id=case.name) for case in UNREAD_APPLICATION_BEFORE_ANY_STEP_CASES]
    )
    async def test_merge_whose_application_cannot_be_read_before_any_step_is_rolled_back_to_open(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        car_person_schema_scope_class: SchemaBranch,
        source_branch: Branch,
        full_regeneration_after_merge: None,
        case: UnreadApplicationCase,
    ) -> None:
        merge_applications = RecordingMergeApplicationStore(order=[])
        merge_applications.read_error = RuntimeError(DATABASE_MESSAGE)
        graph_merge_error = case.graph_merge_error() if case.graph_merge_error is not None else None
        ipam_error = case.ipam_error() if case.ipam_error is not None else None
        harness = self._harness(
            db=db,
            source_branch=source_branch,
            default_branch=default_branch_scope_class,
            merge_applications=merge_applications,
            graph_merge_error=graph_merge_error,
            ipam_error=ipam_error,
            application_id=case.application_id,
        )
        orchestrator = await _with_rollback_handler(
            db=db, harness=harness, source_branch=source_branch, default_branch=default_branch_scope_class
        )

        with pytest.raises(BaseException, match=f"^{re.escape(case.expected_message)}$") as raised:
            await orchestrator.merge(context=_context(default_branch_scope_class))

        if case.raised_as_it_is:
            assert raised.value is graph_merge_error
        else:
            assert isinstance(raised.value, MergeFailedError)
            assert raised.value.__cause__ is (graph_merge_error or ipam_error)
        assert [call.method for call in merge_applications.calls] == [GET_MERGE_APPLICATION]
        assert (await Branch.get_by_name(db=db, name=source_branch.name)).status == BranchStatus.OPEN
        assert await harness.merge_write_blocker.get() is None

    async def test_failed_merge_with_no_application_writes_no_record(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        car_person_schema_scope_class: SchemaBranch,
        source_branch: Branch,
        full_regeneration_after_merge: None,
    ) -> None:
        merge_applications = RecordingMergeApplicationStore(order=[])
        harness = self._harness(
            db=db,
            source_branch=source_branch,
            default_branch=default_branch_scope_class,
            merge_applications=merge_applications,
            ipam_error=RuntimeError(DATABASE_MESSAGE),
        )

        with pytest.raises(MergeFailedError, match=f"^{re.escape(MERGE_FAILED_TEXT)}$"):
            await harness.orchestrator.merge(context=_context(default_branch_scope_class))

        assert harness.rollback_handler.step_timestamps == [[]]
        assert [call.method for call in merge_applications.calls] == [GET_MERGE_APPLICATION]


LIFT_WRITE_PROTECTION = "lift_write_protection"


class _OrderRecordingWriteBlocker(MergeWriteBlocker):
    """Keeps each lift of the write protection in an order that it can share."""

    def __init__(self, cache: MemoryCache, order: list[str]) -> None:
        super().__init__(cache=cache)
        self.order = order

    async def delete(self) -> None:
        self.order.append(LIFT_WRITE_PROTECTION)
        await super().delete()


@dataclass(frozen=True)
class _MergeFailingAfterTheGraphMerge:
    orchestrator: BranchMergeOrchestrator
    cache: MemoryCache
    merge_write_blocker: MergeWriteBlocker
    failure: RuntimeError
    """The error that fails the merge after the graph merge."""


@dataclass(frozen=True)
class FailedCloseOfTheApplicationCase:
    name: str
    expected_record_writes: list[MergeStoreCall]
    """What the merge writes to the store after it read the application."""

    stored_status: SchemaChangeApplicationStatus = SchemaChangeApplicationStatus.APPLIED

    undo_error: Exception | None = None
    close_error: Exception | None = None


FAILED_CLOSE_OF_THE_APPLICATION_CASES: list[FailedCloseOfTheApplicationCase] = [
    FailedCloseOfTheApplicationCase(
        name="deletion_of_the_schema_changes_on_the_default_branch",
        undo_error=RuntimeError(DATABASE_MESSAGE),
        expected_record_writes=[
            MergeStoreCall(method=UNDO_MERGE_COMPLETION, arguments={"application_id": APPLICATION_ID}),
            _close(SchemaChangeApplicationStatus.FAILED, MERGE_FAILED_NOT_ROLLED_BACK_TEXT),
        ],
    ),
    FailedCloseOfTheApplicationCase(
        name="write_of_the_status_of_a_running_application",
        stored_status=SchemaChangeApplicationStatus.RUNNING,
        close_error=RuntimeError(DATABASE_MESSAGE),
        expected_record_writes=[
            _close(SchemaChangeApplicationStatus.ROLLED_BACK, MERGE_FAILED_TEXT),
            _close(SchemaChangeApplicationStatus.FAILED, MERGE_FAILED_NOT_ROLLED_BACK_TEXT),
        ],
    ),
    FailedCloseOfTheApplicationCase(
        name="write_of_the_status_of_an_applied_application",
        close_error=RuntimeError(DATABASE_MESSAGE),
        expected_record_writes=[
            MergeStoreCall(method=UNDO_MERGE_COMPLETION, arguments={"application_id": APPLICATION_ID}),
            _close(SchemaChangeApplicationStatus.ROLLED_BACK, MERGE_FAILED_TEXT),
            _close(SchemaChangeApplicationStatus.FAILED, MERGE_FAILED_NOT_ROLLED_BACK_TEXT),
        ],
    ),
]


class TestRollbackOfAMergeThatFailedAfterTheGraphMerge:
    """A merge fails after the graph merge, and the rollback handler of a merge rolls it back and closes its application."""

    async def _merge(
        self,
        db: InfrahubDatabase,
        source_branch: Branch,
        default_branch: Branch,
        merge_applications: RecordingMergeApplicationStore,
        stored_status: SchemaChangeApplicationStatus = SchemaChangeApplicationStatus.APPLIED,
    ) -> _MergeFailingAfterTheGraphMerge:
        merge_applications.stored_application = _stored_application(
            status=stored_status, step_ats=(FIRST_STEP_AT, SECOND_STEP_AT)
        )
        cache = MemoryCache()
        merge_write_blocker = _OrderRecordingWriteBlocker(cache=cache, order=merge_applications.order)
        failure = RuntimeError(DATABASE_MESSAGE)
        steps: list[str] = []
        harness = _Harness(
            db=db,
            source_branch=source_branch,
            destination_branch=default_branch,
            collector=_ProbingChangelogCollector(merge_write_blocker=merge_write_blocker, steps=steps),
            merge_write_blocker=merge_write_blocker,
            cache=cache,
            steps=steps,
            ipam_diff_parser=_RaisingIpamDiffParser(error=failure),
            application_id=APPLICATION_ID,
            merge_applications=merge_applications,
        )
        rollback_handler = MergeRollbackHandler(
            target_branch=default_branch,
            graph_reverter=await get_component_registry().get_component(DiffMerger, db=db, branch=source_branch),
            schema_manager=registry.schema,
            schema_realigner=DestinationSchemaRealigner(
                db=db, schema_reader=DatabaseStoredSchemaReader(db=db, schema_manager=registry.schema)
            ),
            application_closer=MergeApplicationCloser(merge_applications=merge_applications),
            state_restorer=MergeStateRestorer(
                db=db, source_branch=source_branch, merge_write_blocker=merge_write_blocker, logger=FakeLogger()
            ),
        )
        return _MergeFailingAfterTheGraphMerge(
            orchestrator=orchestrator_with(harness.orchestrator, rollback_handler=rollback_handler),
            cache=cache,
            merge_write_blocker=merge_write_blocker,
            failure=failure,
        )

    async def test_schema_changes_on_the_default_branch_are_deleted_under_the_schema_lock_before_writes_are_allowed(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
        source_branch: Branch,
        full_regeneration_after_merge: None,
        recording_lock_timeline: LockTimeline,
    ) -> None:
        merge_applications = RecordingMergeApplicationStore(order=[], timeline=recording_lock_timeline)
        merge = await self._merge(
            db=db,
            source_branch=source_branch,
            default_branch=default_branch_scope_class,
            merge_applications=merge_applications,
        )

        with pytest.raises(MergeFailedError, match=f"^{re.escape(MERGE_FAILED_TEXT)}$"):
            await merge.orchestrator.merge(context=_context(default_branch_scope_class, account_id=USER_ID))

        assert merge_applications.order == [
            GET_MERGE_APPLICATION,
            UNDO_MERGE_COMPLETION,
            CLOSE_MERGE_APPLICATION,
            LIFT_WRITE_PROTECTION,
        ]
        for method in (UNDO_MERGE_COMPLETION, CLOSE_MERGE_APPLICATION):
            recording_lock_timeline.assert_held_at_checkpoint(GLOBAL_SCHEMA_LOCK, method)
        assert merge_applications.calls_of(CLOSE_MERGE_APPLICATION) == [
            _close(SchemaChangeApplicationStatus.ROLLED_BACK, MERGE_FAILED_TEXT).arguments
        ]
        assert (await Branch.get_by_name(db=db, name="feature")).status is BranchStatus.OPEN

    @pytest.mark.parametrize(
        "case", [pytest.param(case, id=case.name) for case in FAILED_CLOSE_OF_THE_APPLICATION_CASES]
    )
    async def test_failed_close_of_the_application_leaves_the_merge_failed_for_the_recovery(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
        source_branch: Branch,
        full_regeneration_after_merge: None,
        case: FailedCloseOfTheApplicationCase,
    ) -> None:
        merge_applications = RecordingMergeApplicationStore(order=[])
        merge_applications.undo_error = case.undo_error
        merge_applications.close_error = case.close_error
        merge = await self._merge(
            db=db,
            source_branch=source_branch,
            default_branch=default_branch_scope_class,
            merge_applications=merge_applications,
            stored_status=case.stored_status,
        )

        with pytest.raises(MergeFailedError, match=f"^{re.escape(MERGE_FAILED_NOT_ROLLED_BACK_TEXT)}$") as raised:
            await merge.orchestrator.merge(context=_context(default_branch_scope_class, account_id=USER_ID))

        assert raised.value.__cause__ is merge.failure
        assert merge_applications.calls[1:] == case.expected_record_writes
        assert (await Branch.get_by_name(db=db, name="feature")).status is BranchStatus.MERGE_FAILED
        assert await merge.merge_write_blocker.get() == MergeProtection(
            branch="feature", state=MergeProtectionState.MERGE_FAILED
        )
        component = InfrahubComponent(
            cache=merge.cache, db=db, message_bus=BusRecorder(), component_type=ComponentType.API_SERVER
        )
        preview = await build_recovery(
            db=db, cache=merge.cache, component=component, default_branch=default_branch_scope_class
        ).preview()
        assert (preview.outcome, preview.branch) == (RecoveryOutcome.RECOVERABLE, "feature")


COLOR_ADDED = SchemaDiff(
    changed={"TestCar": HashableModelDiff(added={"attributes": HashableModelDiff(added={"color": None})})}
)


class TestSchemaStepsOfAMerge:
    """What a merge gives the steps of its schema changes, and what it tells its followers about the schema."""

    def _harness(
        self, db: InfrahubDatabase, source_branch: Branch, default_branch: Branch, schema_diff: SchemaDiff | None
    ) -> _Harness:
        cache = MemoryCache()
        merge_write_blocker = MergeWriteBlocker(cache=cache)
        steps: list[str] = []
        return _Harness(
            db=db,
            source_branch=source_branch,
            destination_branch=default_branch,
            collector=_ProbingChangelogCollector(merge_write_blocker=merge_write_blocker, steps=steps),
            merge_write_blocker=merge_write_blocker,
            cache=cache,
            steps=steps,
            application_id=APPLICATION_ID,
            schema_step_applier=FixedMergeSchemaStepApplier(schema_diff=schema_diff),
        )

    async def test_steps_run_with_what_the_checks_before_the_graph_merge_returned(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        car_person_schema_scope_class: SchemaBranch,
        source_branch: Branch,
        full_regeneration_after_merge: None,
    ) -> None:
        harness = self._harness(
            db=db, source_branch=source_branch, default_branch=default_branch_scope_class, schema_diff=None
        )
        assert isinstance(harness.graph_merger, _ProbingGraphMerger)

        await harness.orchestrator.merge(context=_context(default_branch_scope_class, account_id=USER_ID))

        assert len(harness.graph_merger.merge_ats) == 1
        assert harness.schema_step_applier.applications == [
            SchemaStepApplication(
                gate_result=harness.gate_result, merge_at=harness.graph_merger.merge_ats[0], user_id=USER_ID
            )
        ]
        assert harness.schema_step_applier.applications[0].gate_result is harness.gate_result
        assert source_branch.status == BranchStatus.MERGED
        assert harness.merge_applications.calls == []

    async def test_schema_difference_of_the_steps_reaches_the_events_with_the_schema_hash_of_the_default_branch(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        car_person_schema_scope_class: SchemaBranch,
        source_branch: Branch,
        full_regeneration_after_merge: None,
    ) -> None:
        harness = self._harness(
            db=db, source_branch=source_branch, default_branch=default_branch_scope_class, schema_diff=COLOR_ADDED
        )

        await harness.orchestrator.merge(context=_context(default_branch_scope_class))

        assert harness.post_merge_dispatcher.dispatched_schema_changes == [
            (COLOR_ADDED, registry.schema.get_schema_branch(name=default_branch_scope_class.name).get_hash())
        ]

    @pytest.mark.parametrize(
        "schema_diff",
        [
            pytest.param(None, id="merge_with_no_step"),
            pytest.param(SchemaDiff(), id="steps_that_left_the_schema_of_the_default_branch_as_it_was"),
        ],
    )
    async def test_merge_that_did_not_change_the_schema_of_the_default_branch_reports_no_schema_change(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        car_person_schema_scope_class: SchemaBranch,
        source_branch: Branch,
        full_regeneration_after_merge: None,
        schema_diff: SchemaDiff | None,
    ) -> None:
        harness = self._harness(
            db=db, source_branch=source_branch, default_branch=default_branch_scope_class, schema_diff=schema_diff
        )

        await harness.orchestrator.merge(context=_context(default_branch_scope_class))

        assert harness.post_merge_dispatcher.dispatched_schema_changes == [(None, None)]


WIDGET_KIND = "TestingWidget"
WIDGET_NAME: dict[str, Any] = {"name": "name", "kind": "Text", "unique": True}
WIDGET_COLOR: dict[str, Any] = {"name": "color", "kind": "Text", "optional": True}


@dataclass(frozen=True)
class MergedSchemaChange:
    """A merge, run with the components that a merge is built with, of a branch that added the color of the widget."""

    default_branch: Branch
    branch_name: str
    widget_of_the_default_branch_id: str
    widget_of_the_branch_id: str
    schema_vertices_in_the_diff: list[str]
    """The UUID of each diff node of the branch that stores the schema, read before the merge."""

    events: list[InfrahubEvent]


class TestMergeOfABranchWithASchemaChange:
    @pytest.fixture(scope="class")
    async def merged(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
        dependency_provider_scope_class: Provider,
    ) -> MergedSchemaChange:
        default_branch = default_branch_scope_class
        await store_default_branch_schema(db=db, default_branch=default_branch)
        await load_schema_file(db=db, branch=default_branch, schema_file=widget_file([WIDGET_NAME]))
        widget_of_the_default_branch = await Node.init(db=db, schema=WIDGET_KIND, branch=default_branch)
        await widget_of_the_default_branch.new(db=db, name="sprocket")
        await widget_of_the_default_branch.save(db=db)

        branch = await create_branch(branch_name="widget-color", db=db)
        await load_schema_file(db=db, branch=branch, schema_file=widget_file([WIDGET_NAME, WIDGET_COLOR]))
        widget_of_the_branch = await Node.init(db=db, schema=WIDGET_KIND, branch=branch)
        await widget_of_the_branch.new(db=db, name="gear", color="teal")
        await widget_of_the_branch.save(db=db)

        component_registry = get_component_registry()
        diff_repository = await component_registry.get_component(DiffRepository, db=db, branch=branch)
        diff_coordinator = await component_registry.get_component(DiffCoordinator, db=db, branch=branch)
        await diff_coordinator.update_branch_diff(base_branch=default_branch, diff_branch=branch)
        tracking_id = BranchTrackingId(name=branch.name)
        data_nodes_in_the_diff = await diff_repository.get_affected_node_uuids(
            diff_branch_name=branch.name, tracking_id=tracking_id, exclude_kinds=INTERNAL_SCHEMA_NODE_KINDS
        )
        schema_vertices_in_the_diff = sorted(
            set(await diff_repository.get_affected_node_uuids(diff_branch_name=branch.name, tracking_id=tracking_id))
            - set(data_nodes_in_the_diff)
        )

        source_branch = await Branch.get_by_name(db=db, name=branch.name)
        async with components_of_a_merge(
            db=db, dependency_provider=dependency_provider_scope_class
        ) as merge_components:
            orchestrator = await build_branch_merge_orchestrator(
                db=db,
                source_branch=source_branch,
                destination_branch=default_branch,
                conflict_gate=RefuseEveryConflictGate(diff_reader=diff_repository),
            )
            await orchestrator.merge(context=_context(default_branch, account_id=USER_ID))

        return MergedSchemaChange(
            default_branch=default_branch,
            branch_name=branch.name,
            widget_of_the_default_branch_id=widget_of_the_default_branch.id,
            widget_of_the_branch_id=widget_of_the_branch.id,
            schema_vertices_in_the_diff=schema_vertices_in_the_diff,
            events=merge_components.event_service.events,
        )

    async def test_merge_emits_no_node_event_for_a_vertex_that_stores_the_schema(
        self, merged: MergedSchemaChange
    ) -> None:
        assert len(merged.schema_vertices_in_the_diff) > 0

        node_events = [event for event in merged.events if isinstance(event, NodeMutatedEvent)]

        assert len(node_events) == 2
        assert {event.node_id: (type(event).__name__, event.kind) for event in node_events} == {
            merged.widget_of_the_branch_id: ("NodeCreatedEvent", WIDGET_KIND),
            merged.widget_of_the_default_branch_id: ("NodeUpdatedEvent", WIDGET_KIND),
        }

    async def test_merge_reports_the_schema_change_of_the_default_branch_once(self, merged: MergedSchemaChange) -> None:
        schema_events = [event for event in merged.events if isinstance(event, SchemaUpdatedEvent)]

        assert len(schema_events) == 1
        assert schema_events[0].branch_name == merged.default_branch.name
        assert (
            schema_events[0].schema_hash
            == registry.schema.get_schema_branch(name=merged.default_branch.name).get_hash()
        )
        assert schema_events[0].changed_elements is not None
        assert schema_events[0].changed_elements.changed_fields == {WIDGET_KIND: ["color"]}

    async def test_unexpected_error_of_the_storage_of_the_validations_rolls_the_application_back(
        self, db: InfrahubDatabase, merged: MergedSchemaChange, dependency_provider_scope_class: Provider
    ) -> None:
        default_branch = merged.default_branch
        branch = await create_branch(branch_name="widget-size", db=db)
        await load_schema_file(
            db=db, branch=branch, schema_file=widget_file([WIDGET_NAME, WIDGET_COLOR, {**WIDGET_COLOR, "name": "size"}])
        )
        for branch_of_the_widget in (default_branch, branch):
            widget = await Node.init(db=db, schema=WIDGET_KIND, branch=branch_of_the_widget)
            await widget.new(db=db, name="cog")
            await widget.save(db=db)

        failure = ValueError("The storage of the validations failed")
        diff_repository = await get_component_registry().get_component(DiffRepository, db=db, branch=branch)
        async with components_of_a_merge(
            db=db, dependency_provider=dependency_provider_scope_class
        ) as merge_components:
            orchestrator = await build_branch_merge_orchestrator(
                db=db,
                source_branch=await Branch.get_by_name(db=db, name=branch.name),
                destination_branch=default_branch,
                conflict_gate=RefuseEveryConflictGate(diff_reader=diff_repository),
            )
            recorder = orchestrator.graph_merger.schema_gate.validation_recorder
            assert isinstance(recorder, MergeValidationRecorder)
            recorder.result_store = RecordingBeforeMergeResultStore(order=[], error=failure)
            with pytest.raises(ValueError, match=r"^The storage of the validations failed$") as raised:
                await orchestrator.merge(context=_context(default_branch, account_id=USER_ID))

        assert raised.value is failure
        application = await latest_merge_application(db=db, branch_name=branch.name)
        assert application.application.status is SchemaChangeApplicationStatus.ROLLED_BACK
        assert application.application.error == (
            "Failed to merge branch 'widget-size'. The merge was rolled back and the default branch is unchanged. Fix "
            "the cause and merge again."
        )
        assert [step.status for step in application.steps] == [SchemaChangeStepStatus.NOT_REACHED]
        assert (await Branch.get_by_name(db=db, name=branch.name)).status is BranchStatus.OPEN
        assert await MergeWriteBlocker(cache=merge_components.cache).get() is None


class TestMergeChangelogOfOwners:
    """The node events of a merge record only the owner changes that the merge writes on the default branch."""

    @pytest.mark.usefixtures("workflow_recorder", "register_core_models_schema")
    async def test_events_leave_out_the_owners_that_the_default_branch_already_held(
        self, db: InfrahubDatabase, default_branch: Branch, dependency_provider: Provider, memory_cache: MemoryCache
    ) -> None:
        dataset = await load_owner_dataset(db=db, default_branch=default_branch)
        tenant_id, rack_id = dataset.ids["tenant-a"], dataset.ids["rack-a"]
        for node_id in (tenant_id, rack_id):
            await set_owners(db=db, branch=default_branch, node_id=node_id, owner_ids=dataset.owners(("dc-emea",)))
        source_branch = await create_branch(db=db, branch_name="owner-events")
        for write_branch in (default_branch, source_branch):
            await set_owners(
                db=db,
                branch=write_branch,
                node_id=tenant_id,
                owner_ids=dataset.owners(("dc-emea", "network-emea")),
            )
        await set_owners(db=db, branch=source_branch, node_id=rack_id, owner_ids=dataset.owners(("security",)))

        event_service = MemoryInfrahubEvent()
        component = await build_worker_component(db=db, cache=memory_cache)
        with (
            override_dependency(build_event_service, lambda: event_service, dependency_provider=dependency_provider),
            override_dependency(build_component, lambda: component, dependency_provider=dependency_provider),
        ):
            diff_repository = await get_component_registry().get_component(DiffRepository, db=db, branch=source_branch)
            orchestrator = await build_branch_merge_orchestrator(
                db=db,
                source_branch=source_branch,
                destination_branch=default_branch,
                conflict_gate=RefuseEveryConflictGate(diff_reader=diff_repository),
            )
            await orchestrator.merge(context=_context(default_branch))

        owner_changes = {
            event.node_id: (attribute.value_previous, attribute.value)
            for event in event_service.events
            if isinstance(event, NodeMutatedEvent)
            and (attribute := event.changelog.attributes.get(OWNERS_FIELD)) is not None
        }
        assert owner_changes == {rack_id: (dataset.owner_list(("dc-emea",)), dataset.owner_list(("security",)))}
