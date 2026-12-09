from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest
from fast_depends import dependency_provider as provider
from infrahub_sdk.uuidt import UUIDT

from infrahub.components import ComponentType
from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.constants import GLOBAL_BRANCH_NAME
from infrahub.core.diff.coordinator import DiffCoordinator
from infrahub.core.diff.merger.exclusion_plan import MergeExclusionPlan, MergeExclusionPlanBuilder
from infrahub.core.diff.merger.merger import DiffMerger
from infrahub.core.diff.repository.repository import DiffRepository
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.merge.failure_recoverer import RecoveryOutcome
from infrahub.core.merge.merge_locker import MERGE_LOCK_KEY
from infrahub.core.merge.schema_realigner import DestinationSchemaRealigner
from infrahub.core.merge.stored_schema_reader import DatabaseStoredSchemaReader
from infrahub.core.merge.write_blocker import MergeProtectionState, MergeWriteBlocker
from infrahub.core.models import SchemaBranchHash
from infrahub.core.node import Node
from infrahub.core.registry import registry
from infrahub.core.rollback import GraphRollbacker
from infrahub.core.schema.constants import INTERNAL_SCHEMA_NODE_KINDS
from infrahub.core.schema_change.enums import (
    SchemaChangeApplicationStatus,
    SchemaChangeApplicationType,
    SchemaChangeStepDirection,
    SchemaChangeStepStatus,
)
from infrahub.core.schema_change.factory import build_merge_application_repository
from infrahub.core.timestamp import Timestamp
from infrahub.database.validation import verify_graph
from infrahub.dependencies.registry import get_component_registry
from infrahub.services.component import InfrahubComponent
from tests.adapters.cache import MemoryCache
from tests.adapters.message_bus import BusRecorder
from tests.component.core.migrations.schema.metadata_helpers import branch_edge_fingerprint, get_node_vertex_metadata
from tests.component.core.schema_change.helpers import SeededStepParent, StepSeed, seed_application_with_steps
from tests.helpers.db_validation import count_branch_edges_at, get_node_metadata
from tests.helpers.schema_change import read_schema_change_records

from .conftest import FailAtBranchResetRecoverer, build_identifier, build_recovery
from .helpers import (
    WIDGET_KIND,
    BranchWithTwoSchemaChanges,
    MergeFailure,
    WorkerStoppedError,
    build_branch_with_two_schema_changes,
    fail_after_the_save_of_a_step,
    fail_after_the_write_of_the_copies,
    fail_merge_with_the_components_of_a_merge,
    read_default_branch_state,
    stop_the_worker_at,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from fast_depends import Provider

    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

USER_ID = "7c1f0e9b-52a4-4d6e-b0c8-3f9a1d2e4b75"
BRANCH_WITH_TWO_SCHEMA_CHANGES = "widget-finish"
SCHEMA_CHANGE_HAS_STEP = "SCHEMA_CHANGE_HAS_STEP"
DEAD_WORKER = "dead-worker"
GLOBAL_EDGES_OF_THE_SECOND_STEP = 3
ROLLED_BACK_BY_THE_RECOVERY_TEXT = "The merge did not end, and the merge recovery rolled it back."
WORKER_STOPPED_TEXT = "The worker that ran the merge stopped before the merge ended."


class _MidMergeFailingDiffMerger(DiffMerger):
    """A real DiffMerger that commits the earlier bulk edges then raises before finishing.

    Reproduces a worker dying partway through the graph write phase: the earlier bulk queries have
    already committed on the default branch when a later one fails, leaving partially merged data with
    no in-process rollback for recovery to clean up.
    """

    async def _bulk_merge_relationship_property_edges(
        self, at: Timestamp, plan: MergeExclusionPlan, excluded_kinds: Sequence[str]
    ) -> None:
        await super()._bulk_merge_relationship_property_edges(at=at, plan=plan, excluded_kinds=excluded_kinds)
        raise ValueError("mid-merge failure injected")


@dataclass
class _MergeDataset:
    """Data loaded once for the ordered fail->recover cycles that share a single branch."""

    branch: Branch
    alice_id: str
    bob_id: str
    original_branched_from: str


class TestRecoveryRollback:
    """Recovery of a failed merge restores the pre-merge default branch and is idempotent (real db).

    The tests intentionally run in definition order against the SAME branch: the class-scoped
    ``merge_dataset`` fixture loads the data once, and each test drives a full merge -> fail -> recover
    cycle on that branch. This exercises that a branch can fail to merge and be recovered repeatedly,
    always leaving the branch OPEN with its data intact so the next test can re-merge it. Because the
    default branch changes with every merge/recover, each test recomputes the branch diff before its
    merge. ``branched_from`` is set only at branch creation, so neither the merge nor the recovery
    touches it; each test asserts it still equals its original value as an invariant guard.
    """

    @pytest.fixture
    async def cache(self) -> MemoryCache:
        return MemoryCache()

    @pytest.fixture
    async def component(
        self, db: InfrahubDatabase, cache: MemoryCache, default_branch_scope_class: Branch
    ) -> InfrahubComponent:
        component = InfrahubComponent(
            cache=cache, db=db, message_bus=BusRecorder(), component_type=ComponentType.API_SERVER
        )
        await component.refresh_heartbeat()
        return component

    @pytest.fixture(scope="class")
    async def merge_dataset(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
        car_person_schema_scope_class: SchemaBranch,
    ) -> _MergeDataset:
        alice = await Node.init(db=db, schema="TestPerson", branch=default_branch_scope_class)
        await alice.new(db=db, name="Alice", height=170)
        await alice.save(db=db)

        branch = await create_branch(branch_name="recover-shared", db=db)
        original_branched_from = branch.get_branched_from()

        alice_on_branch = await NodeManager.get_one(db=db, id=alice.id, branch=branch, raise_on_error=True)
        alice_on_branch.get_attribute("height").value = 200
        await alice_on_branch.save(db=db)
        bob = await Node.init(db=db, schema="TestPerson", branch=branch)
        await bob.new(db=db, name="Bob", height=150)
        await bob.save(db=db)

        return _MergeDataset(
            branch=branch,
            alice_id=alice.id,
            bob_id=bob.id,
            original_branched_from=original_branched_from,
        )

    async def _flag_merge_failed(
        self,
        db: InfrahubDatabase,
        branch: Branch,
        merge_at: Timestamp,
        cache: MemoryCache,
    ) -> MergeWriteBlocker:
        """Hand-set the failed-merge marker the orchestrator would persist, then raise the write block.

        Keys the marker on the timestamp the merge wrote at so recovery can find and roll back the
        partially merged data.
        """
        branch.merge_started_at = merge_at.to_string()
        branch.status = BranchStatus.MERGE_FAILED
        await branch.save(db=db)
        blocker = MergeWriteBlocker(cache=cache)
        await blocker.set(branch=branch.name, state=MergeProtectionState.MERGE_FAILED)
        return blocker

    async def test_recover_restores_graph_and_metadata(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        cache: MemoryCache,
        component: InfrahubComponent,
        merge_dataset: _MergeDataset,
    ) -> None:
        default_branch = default_branch_scope_class
        branch = await Branch.get_by_name(db=db, name=merge_dataset.branch.name)

        component_registry = get_component_registry()
        diff_coordinator = await component_registry.get_component(DiffCoordinator, db=db, branch=branch)
        diff_merger = await component_registry.get_component(DiffMerger, db=db, branch=branch)
        await diff_coordinator.update_branch_diff(base_branch=default_branch, diff_branch=branch)

        pre_merge_fingerprint = await branch_edge_fingerprint(db=db, branch_name=default_branch.name)
        alice_metadata_before = await get_node_metadata(db=db, node_uuid=merge_dataset.alice_id)

        merge_at = Timestamp()
        await diff_merger.merge_graph(at=merge_at)

        # The merge really landed on the default branch before we flag it as failed.
        assert await count_branch_edges_at(db=db, branch_name=default_branch.name, at=merge_at.to_string()) > 0
        alice_after_merge = await NodeManager.get_one(db=db, id=merge_dataset.alice_id, raise_on_error=True)
        assert alice_after_merge.get_attribute("height").value == 200
        assert (await get_node_metadata(db=db, node_uuid=merge_dataset.alice_id))["previous_updated_at"] is not None
        # Bob is new to the default branch: the merge stamps his vertex without a restore snapshot
        # (there was no earlier default-branch value to snapshot).
        bob_after_merge = await get_node_metadata(db=db, node_uuid=merge_dataset.bob_id)
        assert bob_after_merge["updated_at"] is not None
        assert bob_after_merge["previous_updated_at"] is None

        # The merge does not touch branched_from; it stays at its branch-creation value.
        after_merge = await Branch.get_by_name(db=db, name=branch.name)
        assert after_merge.branched_from == merge_dataset.original_branched_from

        blocker = await self._flag_merge_failed(
            db=db,
            branch=after_merge,
            merge_at=merge_at,
            cache=cache,
        )

        recovery = build_recovery(db=db, cache=cache, component=component, default_branch=default_branch)
        report = await recovery.recover()

        assert report.outcome == RecoveryOutcome.RECOVERED
        assert report.branch == branch.name
        assert report.merge_started_at == merge_at.to_string()

        # Graph diff versus the pre-merge snapshot is empty.
        assert await branch_edge_fingerprint(db=db, branch_name=default_branch.name) == pre_merge_fingerprint
        assert await count_branch_edges_at(db=db, branch_name=default_branch.name, at=merge_at.to_string()) == 0

        # Touched-node updated_at/by is restored to its pre-merge value.
        assert await get_node_metadata(db=db, node_uuid=merge_dataset.alice_id) == alice_metadata_before

        # A vertex stamped by the merge without a snapshot must have its merge-time stamps cleared
        assert await get_node_metadata(db=db, node_uuid=merge_dataset.bob_id) == {
            "updated_at": None,
            "previous_updated_at": None,
        }

        # Data on the default branch is reverted.
        alice_main = await NodeManager.get_one(db=db, id=merge_dataset.alice_id, raise_on_error=True)
        assert alice_main.get_attribute("height").value == 170
        assert await NodeManager.get_one(db=db, id=merge_dataset.bob_id) is None

        # The branch is reopened and the write protection is lifted; branched_from was never touched by
        # the merge or the recovery, so it still equals its branch-creation value.
        reloaded = await Branch.get_by_name(db=db, name=branch.name)
        assert reloaded.status == BranchStatus.OPEN
        assert reloaded.branched_from == merge_dataset.original_branched_from
        assert await blocker.get() is None

        await verify_graph(db=db)

        # A second run after a completed recovery finds nothing to do and leaves the graph unchanged.
        second = await recovery.recover()
        assert second.outcome == RecoveryOutcome.NOTHING_TO_RECOVER
        assert await branch_edge_fingerprint(db=db, branch_name=default_branch.name) == pre_merge_fingerprint

    async def test_interrupted_recovery_is_idempotent(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        cache: MemoryCache,
        component: InfrahubComponent,
        merge_dataset: _MergeDataset,
    ) -> None:
        default_branch = default_branch_scope_class
        branch = await Branch.get_by_name(db=db, name=merge_dataset.branch.name)

        component_registry = get_component_registry()
        diff_coordinator = await component_registry.get_component(DiffCoordinator, db=db, branch=branch)
        diff_merger = await component_registry.get_component(DiffMerger, db=db, branch=branch)
        # The prior test's merge/recover cycle left new edges on the default branch, so the persisted
        # diff and the fingerprint must both be recomputed against the current default-branch state
        # before this cycle's merge.
        await diff_coordinator.update_branch_diff(base_branch=default_branch, diff_branch=branch)

        pre_merge_fingerprint = await branch_edge_fingerprint(db=db, branch_name=default_branch.name)

        merge_at = Timestamp()
        await diff_merger.merge_graph(at=merge_at)

        after_merge = await Branch.get_by_name(db=db, name=branch.name)
        blocker = await self._flag_merge_failed(
            db=db,
            branch=after_merge,
            merge_at=merge_at,
            cache=cache,
        )

        # First run: the rollback lands, then the branch reset fails, so the branch stays flagged.
        failing = build_recovery(
            db=db,
            cache=cache,
            component=component,
            default_branch=default_branch,
            recoverer_class=FailAtBranchResetRecoverer,
            merge_write_blocker=blocker,
        )
        first = await failing.recover()

        assert first.outcome == RecoveryOutcome.FAILED
        # The rollback already restored the graph, but the branch stays flagged and protected.
        assert await branch_edge_fingerprint(db=db, branch_name=default_branch.name) == pre_merge_fingerprint
        reloaded = await Branch.get_by_name(db=db, name=branch.name)
        assert reloaded.status == BranchStatus.MERGE_FAILED
        assert await blocker.get() is not None

        # A full re-run re-detects the branch; the second rollback is a safe no-op and it finishes.
        recovery = build_recovery(db=db, cache=cache, component=component, default_branch=default_branch)
        second = await recovery.recover()

        assert second.outcome == RecoveryOutcome.RECOVERED
        assert await branch_edge_fingerprint(db=db, branch_name=default_branch.name) == pre_merge_fingerprint
        assert await count_branch_edges_at(db=db, branch_name=default_branch.name, at=merge_at.to_string()) == 0
        assert await NodeManager.get_one(db=db, id=merge_dataset.bob_id) is None
        # Alice's default-branch value is reverted to its pre-merge height, undoing the merged change.
        alice_main = await NodeManager.get_one(db=db, id=merge_dataset.alice_id, raise_on_error=True)
        assert alice_main.get_attribute("height").value == 170
        reloaded = await Branch.get_by_name(db=db, name=branch.name)
        assert reloaded.status == BranchStatus.OPEN
        assert reloaded.branched_from == merge_dataset.original_branched_from
        assert await blocker.get() is None

        await verify_graph(db=db)

    async def test_recover_restores_partial_graph_after_mid_merge_failure(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        cache: MemoryCache,
        component: InfrahubComponent,
        merge_dataset: _MergeDataset,
    ) -> None:
        default_branch = default_branch_scope_class
        branch = await Branch.get_by_name(db=db, name=merge_dataset.branch.name)

        component_registry = get_component_registry()
        diff_coordinator = await component_registry.get_component(DiffCoordinator, db=db, branch=branch)
        diff_repository = await component_registry.get_component(DiffRepository, db=db, branch=branch)
        diff_merger = _MidMergeFailingDiffMerger(
            db=db,
            source_branch=branch,
            destination_branch=default_branch,
            diff_repository=diff_repository,
            exclusion_plan_builder=MergeExclusionPlanBuilder(),
            rollbacker=GraphRollbacker(db=db),
        )
        await diff_coordinator.update_branch_diff(base_branch=default_branch, diff_branch=branch)

        pre_merge_fingerprint = await branch_edge_fingerprint(db=db, branch_name=default_branch.name)

        merge_at = Timestamp()
        with pytest.raises(ValueError, match=r"^mid-merge failure injected$"):
            await diff_merger.merge_graph(at=merge_at)

        # The earlier bulk queries committed partial data on the default branch before the failure.
        assert await count_branch_edges_at(db=db, branch_name=default_branch.name, at=merge_at.to_string()) > 0

        after_merge = await Branch.get_by_name(db=db, name=branch.name)
        blocker = await self._flag_merge_failed(
            db=db,
            branch=after_merge,
            merge_at=merge_at,
            cache=cache,
        )

        recovery = build_recovery(db=db, cache=cache, component=component, default_branch=default_branch)
        report = await recovery.recover()

        assert report.outcome == RecoveryOutcome.RECOVERED

        # The partially merged graph is fully reverted to its pre-merge state.
        assert await branch_edge_fingerprint(db=db, branch_name=default_branch.name) == pre_merge_fingerprint
        assert await count_branch_edges_at(db=db, branch_name=default_branch.name, at=merge_at.to_string()) == 0
        # Bob (added on the branch) never lands on the default branch, and Alice's height is reverted.
        assert await NodeManager.get_one(db=db, id=merge_dataset.bob_id) is None
        alice_main = await NodeManager.get_one(db=db, id=merge_dataset.alice_id, raise_on_error=True)
        assert alice_main.get_attribute("height").value == 170

        reloaded = await Branch.get_by_name(db=db, name=branch.name)
        assert reloaded.status == BranchStatus.OPEN
        assert reloaded.branched_from == merge_dataset.original_branched_from
        assert await blocker.get() is None

        await verify_graph(db=db)


class TestRecoverySchemaMetadataRestore:
    """Recovery realigns the destination schema hash/changed-at with the rolled-back graph (real db).

    A merge that crashes after writing schema graph and the failed-merge schema metadata leaves the
    destination ``Branch`` vertex carrying a hash/changed-at that disagrees with the rolled-back graph
    (plain vertex properties are not versioned, so the range rollback cannot revert them). Recovery
    recomputes the hash from the graph and restores changed-at from the value persisted at merge start.
    """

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

    async def _flag_failed_source_branch(
        self,
        db: InfrahubDatabase,
        cache: MemoryCache,
        branch_name: str,
        pre_merge_changed_at: str | None,
    ) -> tuple[Branch, MergeWriteBlocker]:
        branch = await create_branch(branch_name=branch_name, db=db)
        branch.status = BranchStatus.MERGE_FAILED
        branch.merge_started_at = Timestamp().to_string()
        branch.pre_merge_destination_schema_changed_at = pre_merge_changed_at
        await branch.save(db=db)
        blocker = MergeWriteBlocker(cache=cache)
        await blocker.set(branch=branch.name, state=MergeProtectionState.MERGE_FAILED)
        return branch, blocker

    async def test_recompute_hash_and_restore_changed_at(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        register_core_models_schema: SchemaBranch,
        cache: MemoryCache,
        component: InfrahubComponent,
    ) -> None:
        # The hash a worker would compute from the destination's rolled-back schema.
        expected_hash = registry.schema.get_schema_branch(name=default_branch.name).get_hash_full()
        pre_merge_changed_at = Timestamp().to_string()

        # A crashed merge left failed-merge schema metadata on the destination Branch vertex.
        default_branch.schema_hash = SchemaBranchHash(main="0" * 32, nodes={"stale": "stale"}, generics={})
        default_branch.schema_changed_at = Timestamp().to_string()
        await default_branch.save(db=db)

        _, blocker = await self._flag_failed_source_branch(
            db=db, cache=cache, branch_name="schema-meta-recover", pre_merge_changed_at=pre_merge_changed_at
        )

        recovery = build_recovery(db=db, cache=cache, component=component, default_branch=default_branch)
        report = await recovery.recover()
        assert report.outcome == RecoveryOutcome.RECOVERED

        reloaded_default = await Branch.get_by_name(db=db, name=default_branch.name)
        assert reloaded_default.schema_hash is not None
        assert reloaded_default.schema_hash.main == expected_hash.main
        assert reloaded_default.schema_changed_at == pre_merge_changed_at
        assert await blocker.get() is None

        # Re-running recovery after the restore finds nothing to do and leaves the metadata unchanged.
        second = await recovery.recover()
        assert second.outcome == RecoveryOutcome.NOTHING_TO_RECOVER
        reloaded_again = await Branch.get_by_name(db=db, name=default_branch.name)
        assert reloaded_again.schema_hash is not None
        assert reloaded_again.schema_hash.main == expected_hash.main
        assert reloaded_again.schema_changed_at == pre_merge_changed_at

    async def test_none_changed_at_is_restored(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        register_core_models_schema: SchemaBranch,
        cache: MemoryCache,
        component: InfrahubComponent,
    ) -> None:
        expected_hash = registry.schema.get_schema_branch(name=default_branch.name).get_hash_full()

        # The destination had no schema_changed_at at merge start, so the merge captured None; the crash
        # then stamped a failed-merge value that recovery must revert back to None.
        default_branch.schema_hash = SchemaBranchHash(main="0" * 32, nodes={"stale": "stale"}, generics={})
        default_branch.schema_changed_at = Timestamp().to_string()
        await default_branch.save(db=db)

        _, blocker = await self._flag_failed_source_branch(
            db=db,
            cache=cache,
            branch_name="schema-meta-recover-none",
            pre_merge_changed_at=None,
        )

        recovery = build_recovery(db=db, cache=cache, component=component, default_branch=default_branch)
        report = await recovery.recover()
        assert report.outcome == RecoveryOutcome.RECOVERED

        reloaded_default = await Branch.get_by_name(db=db, name=default_branch.name)
        assert reloaded_default.schema_hash is not None
        assert reloaded_default.schema_hash.main == expected_hash.main
        # A captured None is restored, not left at the failed-merge value.
        assert reloaded_default.schema_changed_at is None
        assert await blocker.get() is None

    async def test_recomputed_hash_matches_persisted_schema(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        register_core_schema_db: None,
        cache: MemoryCache,
        component: InfrahubComponent,
    ) -> None:
        # The production realignment loads the schema from the DB; this is the one test that persists the
        # schema and proves the DB-loaded hash equals what a worker recomputes from the same graph.
        expected_hash = (await registry.schema.load_schema_from_db(db=db, branch=default_branch)).get_hash_full()
        pre_merge_changed_at = Timestamp().to_string()

        default_branch.schema_hash = SchemaBranchHash(main="0" * 32, nodes={"stale": "stale"}, generics={})
        default_branch.schema_changed_at = Timestamp().to_string()
        await default_branch.save(db=db)

        _, blocker = await self._flag_failed_source_branch(
            db=db, cache=cache, branch_name="schema-meta-recover-db", pre_merge_changed_at=pre_merge_changed_at
        )

        recovery = build_recovery(
            db=db,
            cache=cache,
            component=component,
            default_branch=default_branch,
            schema_realigner=DestinationSchemaRealigner(
                db=db, schema_reader=DatabaseStoredSchemaReader(db=db, schema_manager=registry.schema)
            ),
        )
        report = await recovery.recover()
        assert report.outcome == RecoveryOutcome.RECOVERED

        reloaded_default = await Branch.get_by_name(db=db, name=default_branch.name)
        assert reloaded_default.schema_hash is not None
        assert reloaded_default.schema_hash.main == expected_hash.main
        assert reloaded_default.schema_changed_at == pre_merge_changed_at
        assert await blocker.get() is None


@dataclass(frozen=True)
class StoppedMergeCase:
    name: str
    stop_at: MergeFailure
    application_status_when_stopped: SchemaChangeApplicationStatus
    step_statuses_when_stopped: list[SchemaChangeStepStatus]
    schema_changes_written_on_the_default_branch: int
    step_statuses_after_the_recovery: list[SchemaChangeStepStatus]
    error_after_the_recovery: str
    detected: bool = False
    """Whether the detection of a dead merge flags the branch before the recovery; the recovery is forced otherwise."""


STOPPED_MERGE_CASES: list[StoppedMergeCase] = [
    StoppedMergeCase(
        name="worker_stops_during_the_second_step",
        stop_at=stop_the_worker_at(fail_after_the_save_of_a_step(failing_step=2)),
        application_status_when_stopped=SchemaChangeApplicationStatus.RUNNING,
        step_statuses_when_stopped=[SchemaChangeStepStatus.APPLIED, SchemaChangeStepStatus.RUNNING],
        schema_changes_written_on_the_default_branch=0,
        step_statuses_after_the_recovery=[SchemaChangeStepStatus.ROLLED_BACK, SchemaChangeStepStatus.FAILED],
        error_after_the_recovery=ROLLED_BACK_BY_THE_RECOVERY_TEXT,
    ),
    StoppedMergeCase(
        name="worker_stops_after_the_schema_changes_are_written_on_the_default_branch",
        stop_at=stop_the_worker_at(fail_after_the_write_of_the_copies),
        application_status_when_stopped=SchemaChangeApplicationStatus.APPLIED,
        step_statuses_when_stopped=[SchemaChangeStepStatus.APPLIED, SchemaChangeStepStatus.APPLIED],
        schema_changes_written_on_the_default_branch=2,
        step_statuses_after_the_recovery=[SchemaChangeStepStatus.ROLLED_BACK, SchemaChangeStepStatus.ROLLED_BACK],
        error_after_the_recovery=ROLLED_BACK_BY_THE_RECOVERY_TEXT,
    ),
    StoppedMergeCase(
        name="dead_merge_is_detected_after_the_schema_changes_are_written_on_the_default_branch",
        stop_at=stop_the_worker_at(fail_after_the_write_of_the_copies),
        application_status_when_stopped=SchemaChangeApplicationStatus.APPLIED,
        step_statuses_when_stopped=[SchemaChangeStepStatus.APPLIED, SchemaChangeStepStatus.APPLIED],
        schema_changes_written_on_the_default_branch=2,
        step_statuses_after_the_recovery=[SchemaChangeStepStatus.ROLLED_BACK, SchemaChangeStepStatus.ROLLED_BACK],
        error_after_the_recovery=WORKER_STOPPED_TEXT,
        detected=True,
    ),
]


@dataclass(frozen=True)
class StoppedMergeDataset:
    branch: BranchWithTwoSchemaChanges
    earlier_merge: SeededStepParent
    """The applied application of the merge of an earlier branch that had the same name."""


class TestRecoveryOfAMergeWithTwoSchemaChanges:
    """The recovery of a merge whose worker stopped reverses every step and closes the records of the merge.

    The cases run on the same branch, one after the other: each one merges, stops and recovers, and the recovery
    leaves the branch open for the next one.
    """

    @pytest.fixture(scope="class")
    def dependency_provider(self) -> Provider:
        return provider

    @pytest.fixture(scope="class")
    async def dataset(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> StoppedMergeDataset:
        earlier_merge_at = Timestamp()
        earlier_merge = await seed_application_with_steps(
            db=db,
            branch=default_branch_scope_class.name,
            application_type=SchemaChangeApplicationType.MERGE.value,
            status=SchemaChangeApplicationStatus.APPLIED.value,
            at=earlier_merge_at,
            source_branch=BRANCH_WITH_TWO_SCHEMA_CHANGES,
            steps=[
                StepSeed(
                    direction=SchemaChangeStepDirection.BRANCH_ON_DEFAULT.value,
                    status=SchemaChangeStepStatus.APPLIED.value,
                    schema_change_id=None,
                    source_schema_change_id=str(UUIDT()),
                    at=earlier_merge_at,
                )
            ],
        )
        return StoppedMergeDataset(
            branch=await build_branch_with_two_schema_changes(
                db=db, default_branch=default_branch_scope_class, branch_name=BRANCH_WITH_TWO_SCHEMA_CHANGES
            ),
            earlier_merge=earlier_merge,
        )

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in STOPPED_MERGE_CASES])
    async def test_recovery_restores_the_default_branch_and_rolls_the_application_back(
        self,
        db: InfrahubDatabase,
        dataset: StoppedMergeDataset,
        dependency_provider: Provider,
        case: StoppedMergeCase,
    ) -> None:
        default_branch = dataset.branch.default_branch
        widget_id = dataset.branch.widget_created_after_the_branch
        widget_schema_id = registry.schema.get_schema_branch(name=default_branch.name).get(name=WIDGET_KIND).id
        assert widget_schema_id is not None
        state_before = await read_default_branch_state(db=db, default_branch=default_branch)
        records_before = await read_schema_change_records(db=db)
        schema_changes_before = {uuid for uuid, record in records_before.items() if record.label == "SchemaChange"}

        stopped = await fail_merge_with_the_components_of_a_merge(
            db=db,
            branch_name=BRANCH_WITH_TWO_SCHEMA_CHANGES,
            default_branch=default_branch,
            dependency_provider=dependency_provider,
            user_id=USER_ID,
            fail_at=case.stop_at,
        )

        assert isinstance(stopped.error, WorkerStoppedError)
        merging_branch = await Branch.get_by_name(db=db, name=BRANCH_WITH_TWO_SCHEMA_CHANGES)
        assert merging_branch.status is BranchStatus.MERGING
        assert merging_branch.merge_started_at is not None
        merge_at = Timestamp(merging_branch.merge_started_at)
        merge_applications = build_merge_application_repository(db=db)
        stopped_application = await merge_applications.get_merge_application(
            source_branch=BRANCH_WITH_TWO_SCHEMA_CHANGES, merge_at=merge_at
        )
        assert stopped_application is not None
        assert stopped_application.application.status is case.application_status_when_stopped
        assert [step.status for step in stopped_application.steps] == case.step_statuses_when_stopped
        first_step_at, second_step_at = stopped_application.step_timestamps
        assert merge_at < first_step_at < second_step_at
        # Both steps wrote the same vertices, and the second one wrote on the global branch too.
        assert (await get_node_vertex_metadata(db=db, node_uuid=widget_id)).updated_at == second_step_at.to_string()
        assert (
            await get_node_vertex_metadata(db=db, node_uuid=widget_schema_id)
        ).updated_at == second_step_at.to_string()
        assert (
            await count_branch_edges_at(db=db, branch_name=GLOBAL_BRANCH_NAME, at=second_step_at.to_string())
            == GLOBAL_EDGES_OF_THE_SECOND_STEP
        )
        records_when_stopped = await read_schema_change_records(db=db)
        assert (
            len(
                {uuid for uuid, record in records_when_stopped.items() if record.label == "SchemaChange"}
                - schema_changes_before
            )
            == case.schema_changes_written_on_the_default_branch
        )

        if case.detected:
            await stopped.cache.set(MERGE_LOCK_KEY, f"{Timestamp().to_string()}::{DEAD_WORKER}")
            detection = build_identifier(
                db=db,
                cache=stopped.cache,
                component=stopped.component,
                default_branch=default_branch,
                grace_period_seconds=0,
            )
            assert await detection.scan() == BRANCH_WITH_TWO_SCHEMA_CHANGES
            detected_application = await merge_applications.get_merge_application(
                source_branch=BRANCH_WITH_TWO_SCHEMA_CHANGES, merge_at=merge_at
            )
            assert detected_application is not None
            assert detected_application.application.status is SchemaChangeApplicationStatus.FAILED

        recovery = build_recovery(
            db=db,
            cache=stopped.cache,
            component=stopped.component,
            default_branch=default_branch,
            schema_realigner=DestinationSchemaRealigner(
                db=db, schema_reader=DatabaseStoredSchemaReader(db=db, schema_manager=registry.schema)
            ),
        )
        report = await recovery.recover(force=not case.detected)

        assert report.outcome is RecoveryOutcome.RECOVERED
        assert report.branch == BRANCH_WITH_TWO_SCHEMA_CHANGES
        assert await read_default_branch_state(db=db, default_branch=default_branch) == state_before

        recovered_application = await merge_applications.get_merge_application(
            source_branch=BRANCH_WITH_TWO_SCHEMA_CHANGES, merge_at=merge_at
        )
        assert recovered_application is not None
        assert recovered_application.application.status is SchemaChangeApplicationStatus.ROLLED_BACK
        assert recovered_application.application.error == case.error_after_the_recovery
        assert [step.status for step in recovered_application.steps] == case.step_statuses_after_the_recovery
        records_after = await read_schema_change_records(db=db)
        schema_changes_after = {uuid for uuid, record in records_after.items() if record.label == "SchemaChange"}
        assert schema_changes_after == schema_changes_before
        for step in recovered_application.steps:
            assert [
                uuid for uuid in schema_changes_after if step.uuid in records_after[uuid].peers(SCHEMA_CHANGE_HAS_STEP)
            ] == [step.source_schema_change_id]
        assert {uuid: records_after[uuid] for uuid in dataset.earlier_merge.record_ids} == {
            uuid: records_before[uuid] for uuid in dataset.earlier_merge.record_ids
        }

        reopened_branch = await Branch.get_by_name(db=db, name=BRANCH_WITH_TWO_SCHEMA_CHANGES)
        assert reopened_branch.status is BranchStatus.OPEN
        assert await MergeWriteBlocker(cache=stopped.cache).get() is None
        await verify_graph(db=db, kinds=[WIDGET_KIND, *INTERNAL_SCHEMA_NODE_KINDS])
