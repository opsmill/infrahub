from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest
from infrahub_sdk.uuidt import UUIDT

from infrahub.components import ComponentType
from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.merge.application_closer import MergeApplicationCloser
from infrahub.core.merge.failure_identifier import MergeFailureIdentifier
from infrahub.core.merge.merge_locker import MERGE_LOCK_KEY
from infrahub.core.merge.write_blocker import MergeProtection, MergeProtectionState, MergeWriteBlocker
from infrahub.core.schema_change.enums import SchemaChangeApplicationStatus, SchemaChangeApplicationType
from infrahub.core.schema_change.factory import build_merge_application_repository
from infrahub.core.schema_change.merge_application_repository import MergeApplicationRecord
from infrahub.core.schema_change.models import SchemaChangeApplication
from infrahub.core.timestamp import Timestamp
from infrahub.services.component import InfrahubComponent
from infrahub.worker import WORKER_IDENTITY
from tests.adapters.cache import MemoryCache
from tests.adapters.message_bus import BusRecorder
from tests.component.core.schema_change.helpers import (
    MigrationRecordSeed,
    SeededStepParent,
    StepSeed,
    seed_application_with_steps,
)
from tests.helpers.log import find_logged_event
from tests.helpers.merge_application_doubles import (
    APPLICATION_ID,
    CLOSE_MERGE_APPLICATION,
    GET_MERGE_APPLICATION,
    RecordingMergeApplicationStore,
)
from tests.helpers.schema_change import read_schema_change_records

if TYPE_CHECKING:
    from infrahub.database import InfrahubDatabase

DEAD_WORKER = "dead-worker"
# Shorter than the 600s head start given to merging_branch_for_10m, longer than the zero-age branch in the
# within-grace test.
GRACE_PERIOD_SECONDS = 180
WORKER_STOPPED_TEXT = "The worker that ran the merge stopped before the merge ended."


def _lock_token(worker_id: str) -> str:
    return f"{Timestamp().to_string()}::{worker_id}"


class TestFailureDetection:
    """Detection flips a dead merge to MERGE_FAILED and holds the protection key (real db)."""

    @pytest.fixture
    async def cache(self) -> MemoryCache:
        return MemoryCache()

    @pytest.fixture
    async def component(self, db: InfrahubDatabase, cache: MemoryCache, default_branch: Branch) -> InfrahubComponent:
        # refresh_heartbeat marks THIS worker active
        component = InfrahubComponent(
            cache=cache, db=db, message_bus=BusRecorder(), component_type=ComponentType.API_SERVER
        )
        await component.refresh_heartbeat()
        return component

    def _identifier(
        self, db: InfrahubDatabase, cache: MemoryCache, component: InfrahubComponent, default_branch: Branch
    ) -> MergeFailureIdentifier:
        return MergeFailureIdentifier(
            db=db,
            cache=cache,
            component=component,
            merge_write_blocker=MergeWriteBlocker(cache=cache),
            default_branch=default_branch,
            grace_period_seconds=GRACE_PERIOD_SECONDS,
            merge_applications=build_merge_application_repository(db=db),
            application_closer=MergeApplicationCloser(merge_applications=build_merge_application_repository(db=db)),
        )

    @pytest.fixture
    async def merging_branch_for_10m(self, db: InfrahubDatabase, default_branch: Branch) -> Branch:
        branch = Branch(
            name="failure-detection-merging",
            status=BranchStatus.MERGING,
            branched_from=Timestamp().to_string(),
            merge_started_at=Timestamp().add(seconds=-600).to_string(),
        )
        await branch.save(db=db)
        return branch

    async def test_dead_holder_past_grace_is_flagged(
        self,
        db: InfrahubDatabase,
        cache: MemoryCache,
        component: InfrahubComponent,
        merging_branch_for_10m: Branch,
        default_branch: Branch,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        await cache.set(MERGE_LOCK_KEY, _lock_token(DEAD_WORKER))
        recovery = self._identifier(db, cache, component, default_branch)

        with caplog.at_level("WARNING", logger="infrahub"):
            flagged = await recovery.scan()

        assert flagged == merging_branch_for_10m.name
        reloaded = await Branch.get_by_name(db=db, name=merging_branch_for_10m.name)
        assert reloaded.status == BranchStatus.MERGE_FAILED
        assert await MergeWriteBlocker(cache=cache).get() == MergeProtection(
            branch=merging_branch_for_10m.name, state=MergeProtectionState.MERGE_FAILED
        )
        # Detection emits a structured entry an operator can locate by branch, carrying the dead worker.
        logged = find_logged_event(caplog, event="merge.failure.detected", branch=merging_branch_for_10m.name)
        assert logged is not None
        assert logged["worker_id"] == DEAD_WORKER
        assert logged["merge_started_at"] == merging_branch_for_10m.merge_started_at

    async def test_active_holder_is_not_flagged(
        self,
        db: InfrahubDatabase,
        cache: MemoryCache,
        component: InfrahubComponent,
        merging_branch_for_10m: Branch,
        default_branch: Branch,
    ) -> None:
        await cache.set(MERGE_LOCK_KEY, _lock_token(WORKER_IDENTITY))
        recovery = self._identifier(db, cache, component, default_branch)

        assert await recovery.scan() is None
        reloaded = await Branch.get_by_name(db=db, name=merging_branch_for_10m.name)
        assert reloaded.status == BranchStatus.MERGING

    async def test_within_grace_is_not_flagged(
        self, db: InfrahubDatabase, cache: MemoryCache, component: InfrahubComponent, default_branch: Branch
    ) -> None:
        branch = Branch(
            name="failure-detection-young-merge",
            status=BranchStatus.MERGING,
            branched_from=Timestamp().to_string(),
            merge_started_at=Timestamp().to_string(),
        )
        await branch.save(db=db)
        await cache.set(MERGE_LOCK_KEY, _lock_token(DEAD_WORKER))
        recovery = self._identifier(db, cache, component, default_branch)

        assert await recovery.scan() is None
        reloaded = await Branch.get_by_name(db=db, name=branch.name)
        assert reloaded.status == BranchStatus.MERGING

    async def test_scan_is_idempotent(
        self,
        db: InfrahubDatabase,
        cache: MemoryCache,
        component: InfrahubComponent,
        merging_branch_for_10m: Branch,
        default_branch: Branch,
    ) -> None:
        await cache.set(MERGE_LOCK_KEY, _lock_token(DEAD_WORKER))
        recovery = self._identifier(db, cache, component, default_branch)

        assert await recovery.scan() == merging_branch_for_10m.name
        # A second pass finds no MERGING branch (it is now MERGE_FAILED), so it is a no-op.
        assert await recovery.scan() is None
        reloaded = await Branch.get_by_name(db=db, name=merging_branch_for_10m.name)
        assert reloaded.status == BranchStatus.MERGE_FAILED


@dataclass(frozen=True)
class ProtectionWithoutAMergingBranchCase:
    name: str
    lock_worker_id: str | None
    """The worker that holds the merge lock; none when no worker holds it."""

    expected_protection: MergeProtection | None


PROTECTION_WITHOUT_A_MERGING_BRANCH_CASES = [
    ProtectionWithoutAMergingBranchCase(
        name="merge_lock_held_by_a_live_worker_keeps_the_protection",
        lock_worker_id=WORKER_IDENTITY,
        expected_protection=MergeProtection(branch="waiting-merge", state=MergeProtectionState.MERGING),
    ),
    ProtectionWithoutAMergingBranchCase(
        name="merge_lock_held_by_a_stopped_worker_lifts_the_protection",
        lock_worker_id=DEAD_WORKER,
        expected_protection=None,
    ),
    ProtectionWithoutAMergingBranchCase(
        name="merge_lock_not_held_lifts_the_protection",
        lock_worker_id=None,
        expected_protection=None,
    ),
]


class TestProtectionWithoutAMergingBranch:
    """A merge sets the protection before it saves its branch as merging, while it waits for the graph lock."""

    @pytest.mark.parametrize("case", PROTECTION_WITHOUT_A_MERGING_BRANCH_CASES, ids=lambda case: case.name)
    async def test_scan_lifts_the_protection_only_when_no_live_worker_holds_the_merge_lock(
        self, db: InfrahubDatabase, default_branch: Branch, case: ProtectionWithoutAMergingBranchCase
    ) -> None:
        cache = MemoryCache()
        component = InfrahubComponent(
            cache=cache, db=db, message_bus=BusRecorder(), component_type=ComponentType.API_SERVER
        )
        await component.refresh_heartbeat()
        if case.lock_worker_id is not None:
            await cache.set(MERGE_LOCK_KEY, _lock_token(case.lock_worker_id))
        merge_write_blocker = MergeWriteBlocker(cache=cache)
        await merge_write_blocker.set(branch="waiting-merge", state=MergeProtectionState.MERGING)
        identifier = MergeFailureIdentifier(
            db=db,
            cache=cache,
            component=component,
            merge_write_blocker=merge_write_blocker,
            default_branch=default_branch,
            grace_period_seconds=GRACE_PERIOD_SECONDS,
            merge_applications=build_merge_application_repository(db=db),
            application_closer=MergeApplicationCloser(merge_applications=build_merge_application_repository(db=db)),
        )

        assert await identifier.scan() is None
        assert await merge_write_blocker.get() == case.expected_protection


@dataclass(frozen=True)
class DeadMergeApplicationCase:
    name: str
    status: str
    step_statuses: list[str]
    """The status of each step of the application when the worker stopped; each step has one migration record."""

    migration_statuses: list[str]
    expected_status: str
    expected_error: str | None
    expected_step_statuses: list[str]
    expected_migration_statuses: list[str]


DEAD_MERGE_APPLICATION_CASES: list[DeadMergeApplicationCase] = [
    DeadMergeApplicationCase(
        name="worker_stopped_during_a_step",
        status="running",
        step_statuses=["applied", "running", "waiting"],
        migration_statuses=["applied", "running", "waiting"],
        expected_status="failed",
        expected_error=WORKER_STOPPED_TEXT,
        expected_step_statuses=["applied", "failed", "not_reached"],
        expected_migration_statuses=["applied", "failed", "cancelled"],
    ),
    DeadMergeApplicationCase(
        name="worker_stopped_after_the_schema_changes_were_written_on_the_default_branch",
        status="applied",
        step_statuses=["applied", "applied", "applied"],
        migration_statuses=["applied", "applied", "applied"],
        expected_status="failed",
        expected_error=WORKER_STOPPED_TEXT,
        expected_step_statuses=["applied", "applied", "applied"],
        expected_migration_statuses=["applied", "applied", "applied"],
    ),
    DeadMergeApplicationCase(
        name="application_that_the_checks_before_the_merge_refused_is_left_as_it_is",
        status="refused",
        step_statuses=["not_reached", "not_reached", "not_reached"],
        migration_statuses=["waiting", "waiting", "waiting"],
        expected_status="refused",
        expected_error=None,
        expected_step_statuses=["not_reached", "not_reached", "not_reached"],
        expected_migration_statuses=["waiting", "waiting", "waiting"],
    ),
]


class TestApplicationOfADeadMerge:
    """Detection sets the application of the merge that it flags to failed, and no other application."""

    @pytest.fixture
    async def cache(self) -> MemoryCache:
        return MemoryCache()

    @pytest.fixture
    async def component(self, db: InfrahubDatabase, cache: MemoryCache, default_branch: Branch) -> InfrahubComponent:
        component = InfrahubComponent(
            cache=cache, db=db, message_bus=BusRecorder(), component_type=ComponentType.API_SERVER
        )
        await component.refresh_heartbeat()
        return component

    async def _seed_merge(
        self, db: InfrahubDatabase, default_branch: Branch, source_branch: str, case: DeadMergeApplicationCase, at: str
    ) -> SeededStepParent:
        return await seed_application_with_steps(
            db=db,
            branch=default_branch.name,
            application_type="merge",
            status=case.status,
            at=Timestamp(at),
            source_branch=source_branch,
            steps=[
                StepSeed(
                    direction="branch_on_default",
                    status=step_status,
                    schema_change_id=None,
                    source_schema_change_id=str(UUIDT()),
                    migrations=[MigrationRecordSeed(field_name="color", status=migration_status)],
                )
                for step_status, migration_status in zip(case.step_statuses, case.migration_statuses, strict=True)
            ],
        )

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in DEAD_MERGE_APPLICATION_CASES])
    async def test_application_of_the_flagged_merge_is_failed_and_an_earlier_one_of_the_same_branch_name_is_unchanged(
        self,
        db: InfrahubDatabase,
        cache: MemoryCache,
        component: InfrahubComponent,
        default_branch: Branch,
        case: DeadMergeApplicationCase,
    ) -> None:
        branch = Branch(
            name="dead-merge",
            status=BranchStatus.MERGING,
            branched_from=Timestamp().to_string(),
            merge_started_at=Timestamp().add(seconds=-600).to_string(),
        )
        await branch.save(db=db)
        assert branch.merge_started_at is not None
        earlier_merge = await seed_application_with_steps(
            db=db,
            branch=default_branch.name,
            application_type="merge",
            status="applied",
            at=Timestamp(branch.merge_started_at).add(seconds=-3600),
            source_branch=branch.name,
            steps=[
                StepSeed(
                    direction="branch_on_default",
                    status="applied",
                    schema_change_id=None,
                    source_schema_change_id=str(UUIDT()),
                    migrations=[MigrationRecordSeed(field_name="color", status="applied")],
                )
            ],
        )
        dead_merge = await self._seed_merge(
            db=db, default_branch=default_branch, source_branch=branch.name, case=case, at=branch.merge_started_at
        )
        records_before = await read_schema_change_records(db=db)
        await cache.set(MERGE_LOCK_KEY, _lock_token(DEAD_WORKER))
        identifier = MergeFailureIdentifier(
            db=db,
            cache=cache,
            component=component,
            merge_write_blocker=MergeWriteBlocker(cache=cache),
            default_branch=default_branch,
            grace_period_seconds=GRACE_PERIOD_SECONDS,
            merge_applications=build_merge_application_repository(db=db),
            application_closer=MergeApplicationCloser(merge_applications=build_merge_application_repository(db=db)),
        )

        assert await identifier.scan() == branch.name

        records = await read_schema_change_records(db=db)
        application = records[dead_merge.id].properties
        assert application["status"] == case.expected_status
        assert application.get("error") == case.expected_error
        assert [records[step.id].properties["status"] for step in dead_merge.steps] == case.expected_step_statuses
        assert [
            records[step.migration_ids[0]].properties["status"] for step in dead_merge.steps
        ] == case.expected_migration_statuses
        assert {uuid: records[uuid] for uuid in earlier_merge.record_ids} == {
            uuid: records_before[uuid] for uuid in earlier_merge.record_ids
        }
        assert (await Branch.get_by_name(db=db, name=branch.name)).status == BranchStatus.MERGE_FAILED


DATABASE_MESSAGE = "Neo.TransientError.General.DatabaseUnavailable: the database is not available"


@dataclass(frozen=True)
class UnclosedApplicationCase:
    name: str
    read_fails: bool
    expected_calls: list[str]
    """The methods of the store that the detection calls, in order."""


UNCLOSED_APPLICATION_CASES: list[UnclosedApplicationCase] = [
    UnclosedApplicationCase(
        name="read_of_the_application_fails", read_fails=True, expected_calls=[GET_MERGE_APPLICATION]
    ),
    UnclosedApplicationCase(
        name="close_of_the_application_fails",
        read_fails=False,
        expected_calls=[GET_MERGE_APPLICATION, CLOSE_MERGE_APPLICATION],
    ),
]


class TestApplicationOfADeadMergeThatCannotBeClosed:
    """Detection that cannot close the application of the merge it flags still flags the merge and protects the default branch."""

    @pytest.fixture
    async def cache(self) -> MemoryCache:
        return MemoryCache()

    @pytest.fixture
    async def component(self, db: InfrahubDatabase, cache: MemoryCache, default_branch: Branch) -> InfrahubComponent:
        component = InfrahubComponent(
            cache=cache, db=db, message_bus=BusRecorder(), component_type=ComponentType.API_SERVER
        )
        await component.refresh_heartbeat()
        return component

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in UNCLOSED_APPLICATION_CASES])
    async def test_scan_flags_the_merge_and_logs_the_error_of_the_application(
        self,
        db: InfrahubDatabase,
        cache: MemoryCache,
        component: InfrahubComponent,
        default_branch: Branch,
        caplog: pytest.LogCaptureFixture,
        case: UnclosedApplicationCase,
    ) -> None:
        branch = Branch(
            name="dead-merge-unclosed",
            status=BranchStatus.MERGING,
            branched_from=Timestamp().to_string(),
            merge_started_at=Timestamp().add(seconds=-600).to_string(),
        )
        await branch.save(db=db)
        assert branch.merge_started_at is not None
        merge_applications = RecordingMergeApplicationStore(order=[])
        merge_applications.stored_application = MergeApplicationRecord(
            application=SchemaChangeApplication(
                uuid=APPLICATION_ID,
                target_branch=default_branch.name,
                application_type=SchemaChangeApplicationType.MERGE,
                status=SchemaChangeApplicationStatus.RUNNING,
                at=branch.merge_started_at,
                created_at=branch.merge_started_at,
                created_by="account-1",
                updated_at=branch.merge_started_at,
                updated_by="account-1",
                source_branch=branch.name,
            ),
            steps=(),
        )
        if case.read_fails:
            merge_applications.read_error = RuntimeError(DATABASE_MESSAGE)
        else:
            merge_applications.close_error = RuntimeError(DATABASE_MESSAGE)
        await cache.set(MERGE_LOCK_KEY, _lock_token(DEAD_WORKER))
        identifier = MergeFailureIdentifier(
            db=db,
            cache=cache,
            component=component,
            merge_write_blocker=MergeWriteBlocker(cache=cache),
            default_branch=default_branch,
            grace_period_seconds=GRACE_PERIOD_SECONDS,
            merge_applications=merge_applications,
            application_closer=MergeApplicationCloser(merge_applications=merge_applications),
        )

        with caplog.at_level("ERROR", logger="infrahub"):
            flagged = await identifier.scan()

        assert flagged == branch.name
        assert merge_applications.order == case.expected_calls
        assert (await Branch.get_by_name(db=db, name=branch.name)).status == BranchStatus.MERGE_FAILED
        assert await MergeWriteBlocker(cache=cache).get() == MergeProtection(
            branch=branch.name, state=MergeProtectionState.MERGE_FAILED
        )
        assert find_logged_event(caplog, event="merge.failure.application_not_closed", branch=branch.name) is not None
