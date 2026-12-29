from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, override

import pytest

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.branch.status_checker import BranchStatusChecker
from infrahub.context import InfrahubContext
from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.constants import SYSTEM_USER_ID
from infrahub.core.diff.coordinator import DiffCoordinator
from infrahub.core.diff.repository.repository import DiffRepository
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.merge.schema_plan_builder import MergeRegistrySchemaReader
from infrahub.core.merge.schema_step_applier import MergeSchemaStepApplier, StepsCompletion, StepsFinalCheck
from infrahub.core.merge.stored_schema_reader import DatabaseStoredSchemaReader
from infrahub.core.merge.write_blocker import MergeWriteBlocker
from infrahub.core.node import Node
from infrahub.core.rebase.branch_changes_reader import NoBranchChangesReader
from infrahub.core.rebase.factory import build_rebase_orchestrator, build_stopped_rebase_ender
from infrahub.core.rebase.orchestrator import RebaseOrchestrator
from infrahub.core.rebase.refresh_announcer import SilentBranchRefreshAnnouncer
from infrahub.core.rebase.refusals import REBASE_UNRESOLVED_CONFLICT_ADVICE
from infrahub.core.registry import registry
from infrahub.core.schema.migration_runner import MigrationExecutor, SchemaUpdateMigrationRunner
from infrahub.core.schema_change.enums import SchemaChangeApplicationType, SchemaChangeRecordLabel
from infrahub.core.schema_change.factory import (
    build_merge_schema_plan_builder,
    build_rebase_application_repository,
    build_schema_change_repository,
    build_stored_schema_changes_reader,
)
from infrahub.core.timestamp import Timestamp
from infrahub.database.validation import verify_graph
from infrahub.dependencies.registry import get_component_registry
from infrahub.exceptions import MergeFinalCheckFailedError, MergeSchemaStepFailedError, RebaseNotEndedError
from infrahub.workers.dependencies import build_cache
from tests.adapters.cache import MemoryCache
from tests.adapters.worker_liveness import StaticWorkerLiveness
from tests.adapters.workflow import WorkflowRecorder
from tests.helpers.branch_edges import has_end_time, holds_previous_start_time, read_edges
from tests.helpers.component import build_worker_component
from tests.helpers.dependency_override import override_dependency
from tests.helpers.failing_migration import MigrationFailure, failing_migration
from tests.helpers.schema.wheeled_car import CAR_ONLY_SCHEMA
from tests.helpers.schema_change import read_schema_change_records
from tests.helpers.schema_load import load_schema_on_branch
from tests.helpers.stopped_rebase_move import (
    stop_move_after_its_first_batch,
    stop_rebase_after_the_first_batch_of_its_move,
    stop_removal_after_its_first_batch,
)
from tests.helpers.workflow_override import override_workflow

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from fast_depends import Provider

    from infrahub.core.merge.schema_gate import MergeSchemaGateResult
    from infrahub.core.merge.schema_plan_builder import MergeSchemaPlan
    from infrahub.core.migrations.schema.node_scope import MigrationNodeScope
    from infrahub.core.models import SchemaUpdateMigrationInfo
    from infrahub.core.rebase.protocols import (
        GraphRebaser,
        RebaseEnder,
        RebaseStateStore,
        SchemaGate,
        StepApplierBuilder,
    )
    from infrahub.core.rebase.refusals import RebaseFailure
    from infrahub.core.rebase.stopped_rebase_ender import StoppedRebaseEnder, StoppedRebaseOutcome
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.merge_application_repository import MergeApplicationRecord
    from infrahub.database import InfrahubDatabase
    from tests.helpers.branch_state import BranchState

USER_ID = "17a41f28-3bbd-4b6d-9b55-6f0c5d2a8e11"
STOPPED_WORKER_ID = "task-worker-that-stopped"

FIRST_NAME_ON_THE_BRANCH = "accord-sport"
LAST_NAME_ON_THE_BRANCH = "accord-touring"

NO_GRACE_PERIOD_SECONDS = 0
"""The grace period of a component that a test builds, so that no setting decides whether a rebase reads as running."""

REBASE_DEADLINE_SECONDS = 120
"""How long a rebase that a test awaits may take to end."""


@dataclass(frozen=True)
class DefaultBranchCars:
    """Two cars of the default branch, in a database that holds the core schema and the car schema."""

    renamed_car_id: str
    """The car whose name each branch of a test changes twice."""

    car_of_default_branch_id: str
    """The car whose name the default branch changes after each branch of a test is created."""


@dataclass(frozen=True)
class CarBranch:
    """A branch that created two cars and changed the name of a car of the default branch twice."""

    branch: Branch
    renamed_car_id: str
    """The car of the default branch whose name the branch changed twice."""

    car_of_default_branch_id: str
    """The car whose name the default branch changed after the branch was created."""

    name_on_default_branch: str
    """The name that the default branch gave that car after the branch was created."""


async def create_default_branch_cars(db: InfrahubDatabase, default_branch: Branch) -> DefaultBranchCars:
    """Load the car schema on the default branch, which holds the core schema in the database, and create two cars."""
    await load_schema_on_branch(db=db, branch=default_branch, schema=CAR_ONLY_SCHEMA)
    cars: dict[str, Node] = {}
    for name in ("accord", "civic"):
        cars[name] = await Node.init(db=db, schema="TestCar", branch=default_branch)
        await cars[name].new(db=db, name=name)
        await cars[name].save(db=db)
    return DefaultBranchCars(renamed_car_id=cars["accord"].id, car_of_default_branch_id=cars["civic"].id)


async def create_car_branch(
    db: InfrahubDatabase, default_branch: Branch, cars: DefaultBranchCars, branch_name: str
) -> CarBranch:
    """Create a branch that creates two cars and renames a car twice, then rename another car on the default branch.

    The second change of the name ends the edge of the first one, so the branch holds an edge that it closed. The
    name that the default branch gives holds the name of the branch, so each branch receives a change of its own.
    """
    branch = await create_branch(db=db, branch_name=branch_name)
    for name in ("volt", "bolt"):
        car = await Node.init(db=db, schema="TestCar", branch=branch)
        await car.new(db=db, name=name)
        await car.save(db=db)
    for name in (FIRST_NAME_ON_THE_BRANCH, LAST_NAME_ON_THE_BRANCH):
        car = await NodeManager.get_one(db=db, id=cars.renamed_car_id, branch=branch, raise_on_error=True)
        car.name.value = name
        await car.save(db=db)
    name_on_default_branch = f"civic-after-{branch_name}"
    car = await NodeManager.get_one(db=db, id=cars.car_of_default_branch_id, branch=default_branch, raise_on_error=True)
    car.name.value = name_on_default_branch
    await car.save(db=db)
    return CarBranch(
        branch=branch,
        renamed_car_id=cars.renamed_car_id,
        car_of_default_branch_id=cars.car_of_default_branch_id,
        name_on_default_branch=name_on_default_branch,
    )


async def read_hash_of_schema_in_database(db: InfrahubDatabase, branch_name: str) -> str:
    """Return the hash of the schema that the database holds for the branch, at the `branched_from` that it stores."""
    stored = await Branch.get_by_name(db=db, name=branch_name)
    return (await registry.schema.load_schema_from_db(db=db, branch=stored)).get_hash()


async def read_statuses_of_rebase_applications(db: InfrahubDatabase, branch_name: str) -> dict[str, str]:
    """Return the status of each application of a rebase that the database holds for the branch, by the ID of the application."""
    return {
        application_id: str(record.properties["status"])
        for application_id, record in (await read_schema_change_records(db=db)).items()
        if record.label == SchemaChangeRecordLabel.APPLICATION.value
        and record.properties["application_type"] == SchemaChangeApplicationType.REBASE.value
        and record.properties["target_branch"] == branch_name
    }


async def read_rebase_application(db: InfrahubDatabase, branch_name: str) -> MergeApplicationRecord:
    """Return the latest stored application of a rebase of the branch, with its steps."""
    application = await build_rebase_application_repository(db=db).get_latest_merge_application(branch=branch_name)
    assert application is not None
    return application


async def set_value_on_branch(
    db: InfrahubDatabase, cache: MemoryCache, branch_name: str, node_id: str, attribute_name: str, value: str
) -> None:
    """Change the value of a node on a branch once the check that precedes each write of a user has accepted it."""
    branch = await Branch.get_by_name(db=db, name=branch_name)
    await BranchStatusChecker(db=db, merge_write_blocker=MergeWriteBlocker(cache=cache)).check(branch=branch)
    node = await NodeManager.get_one(db=db, id=node_id, branch=branch, raise_on_error=True)
    node.get_attribute(name=attribute_name).value = value
    await node.save(db=db)
    stored = await NodeManager.get_one(db=db, id=node_id, branch=branch, raise_on_error=True)
    assert stored.get_attribute(name=attribute_name).value == value


async def assert_branch_is_rebased(
    db: InfrahubDatabase, branch_name: str, before: BranchState, later_than: Timestamp
) -> None:
    """Assert that the branch is `OPEN` at a rebase time later than `later_than`, with the schema hash that it had.

    Each edge that the branch kept starts at the rebase time, and no edge holds an end time or a stored start time.
    """
    stored = await Branch.get_by_name(db=db, name=branch_name)
    assert stored.status is BranchStatus.OPEN
    assert stored.rebase_started_at is None
    assert stored.status_before_rebase is None
    assert Timestamp(stored.get_branched_from()) > later_than
    edges = await read_edges(db=db, branch_name=branch_name)
    assert len(edges) == len([edge for edge in before.edges.values() if not has_end_time(edge)])
    assert {edge.properties["from"] for edge in edges.values()} == {stored.branched_from}
    assert [edge for edge in edges.values() if holds_previous_start_time(edge) or has_end_time(edge)] == []
    assert before.schema_hash is not None
    assert stored.active_schema_hash.main == before.schema_hash.main
    assert stored.schema_changed_at == before.schema_changed_at
    assert await read_hash_of_schema_in_database(db=db, branch_name=branch_name) == before.schema_hash.main
    await verify_graph(db=db)


@dataclass(frozen=True)
class SchemaChangeOfDefaultBranch:
    origin_schema: SchemaBranch
    candidate_schema: SchemaBranch
    migrations: list[SchemaUpdateMigrationInfo]


async def run_migrations_of_step(
    db: InfrahubDatabase,
    branch: Branch,
    schema_change: SchemaChangeOfDefaultBranch,
    migrations: list[SchemaUpdateMigrationInfo],
    at: Timestamp,
    node_scope: MigrationNodeScope | None,
    operation_ats: Sequence[Timestamp],
) -> None:
    """Run migrations of a schema change of the default branch on a rebased branch, as a step after the rebase does."""
    errors, exception = await SchemaUpdateMigrationRunner(
        executor=MigrationExecutor.DIRECT, record_store=build_schema_change_repository(db=db)
    ).run(
        branch=branch,
        origin_schema=schema_change.origin_schema,
        candidate_schema=schema_change.candidate_schema,
        at=at,
        migrations=migrations,
        context=None,
        user_id=SYSTEM_USER_ID,
        step_id=None,
        node_scope=node_scope,
        operation_ats=operation_ats,
    )
    assert (errors, exception) == ([], None)


async def plan_rebase(db: InfrahubDatabase, branch: Branch, default_branch: Branch) -> MergeSchemaPlan:
    """Plan the steps of a rebase of the branch now, from the schemas of the registry and the stored schema changes."""
    plan_builder = build_merge_schema_plan_builder(
        db=db,
        schema_reader=DatabaseStoredSchemaReader(db=db, schema_manager=registry.schema),
        current_schemas=MergeRegistrySchemaReader(schema_source=registry.schema),
        schema_changes_reader=build_stored_schema_changes_reader(db=db),
        unresolved_conflict_advice=REBASE_UNRESOLVED_CONFLICT_ADVICE,
    )
    return await plan_builder.build(branch=branch, default_branch=default_branch, at=Timestamp())


def build_context(default_branch: Branch) -> InfrahubContext:
    return InfrahubContext.init(
        branch=default_branch, account=AccountSession(account_id=USER_ID, auth_type=AuthType.NONE)
    )


def build_ender(db: InfrahubDatabase) -> StoppedRebaseEnder:
    """Build the ender for a caller that holds the rebase lock, which reads no worker and sends no message."""
    return build_stopped_rebase_ender(
        db=db,
        cache=MemoryCache(),
        worker_liveness=StaticWorkerLiveness(active_worker_ids=set()),
        grace_period_seconds=NO_GRACE_PERIOD_SECONDS,
        refresh_announcer=SilentBranchRefreshAnnouncer(),
    )


async def build_orchestrator(
    db: InfrahubDatabase, default_branch: Branch, branch: Branch, cache: MemoryCache
) -> RebaseOrchestrator:
    """Build the orchestrator of a rebase for the branch object that is given."""
    component_registry = get_component_registry()
    return build_rebase_orchestrator(
        db=db,
        branch=branch,
        default_branch=default_branch,
        cache=cache,
        worker_liveness=await build_worker_component(db=db, cache=cache),
        grace_period_seconds=NO_GRACE_PERIOD_SECONDS,
        global_locks_to_clear=(),
        diff_repository=await component_registry.get_component(DiffRepository, db=db, branch=branch),
        diff_coordinator=await component_registry.get_component(DiffCoordinator, db=db, branch=branch),
        refresh_announcer=SilentBranchRefreshAnnouncer(),
        branch_changes_reader=NoBranchChangesReader(),
        log=logging.getLogger(__name__),
    )


async def rebase_branch(
    *, db: InfrahubDatabase, default_branch: Branch, branch: Branch, dependency_provider: Provider
) -> Branch:
    """Rebase a branch on a memory cache, record the workflows that it submits, and return the stored branch."""
    cache = MemoryCache()
    with (
        override_dependency(build_cache, lambda: cache, dependency_provider=dependency_provider),
        override_workflow(WorkflowRecorder(), dependency_provider=dependency_provider),
    ):
        orchestrator = await build_orchestrator(db=db, default_branch=default_branch, branch=branch, cache=cache)
        await orchestrator.rebase(context=build_context(default_branch=default_branch), user_id=USER_ID)
    return await Branch.get_by_name(db=db, name=branch.name)


class WorkerStoppedError(Exception):
    """The error of the end of a rebase whose worker stopped."""


class EnderOfAStoppedWorker:
    """An ender that ends nothing for a rebase that failed, as when the worker of that rebase stopped.

    The end of an earlier rebase runs as the ender that is given runs it.
    """

    def __init__(self, *, ender: RebaseEnder) -> None:
        self.ender = ender

    async def end(self, *, branch: Branch, user_id: str) -> StoppedRebaseOutcome:
        return await self.ender.end(branch=branch, user_id=user_id)

    async def end_under_graph_lock(
        self,
        *,
        branch: Branch,
        failure: RebaseFailure,
        user_id: str,
    ) -> StoppedRebaseOutcome:
        raise WorkerStoppedError(f"The worker of the rebase of branch '{branch.name}' stopped")


def replace_collaborators(
    orchestrator: RebaseOrchestrator,
    *,
    stopped_rebase_ender: RebaseEnder | None = None,
    state_store: RebaseStateStore | None = None,
    graph_rebaser: GraphRebaser | None = None,
    build_step_applier: StepApplierBuilder | None = None,
    schema_gate: SchemaGate | None = None,
) -> RebaseOrchestrator:
    """Return an orchestrator with the collaborators that are given in place of those of `orchestrator`."""
    return RebaseOrchestrator(
        branch=orchestrator.branch,
        default_branch=orchestrator.default_branch,
        apply_gate=orchestrator.apply_gate,
        rebase_gate=orchestrator.rebase_gate,
        rebase_locker=orchestrator.rebase_locker,
        stopped_rebase_ender=stopped_rebase_ender or orchestrator.stopped_rebase_ender,
        lock_cleaner=orchestrator.lock_cleaner,
        global_locks_to_clear=orchestrator.global_locks_to_clear,
        lock_registry=orchestrator.lock_registry,
        diff_locker=orchestrator.diff_locker,
        state_store=state_store or orchestrator.state_store,
        refresh_announcer=orchestrator.refresh_announcer,
        diff_update_requester=orchestrator.diff_update_requester,
        diff_reader=orchestrator.diff_reader,
        branch_changes_reader=orchestrator.branch_changes_reader,
        merge_applications=orchestrator.merge_applications,
        schema_gate=schema_gate or orchestrator.schema_gate,
        build_step_applier=build_step_applier or orchestrator.build_step_applier,
        schema_manager=orchestrator.schema_manager,
        lineage_builder=orchestrator.lineage_builder,
        graph_rebaser=graph_rebaser or orchestrator.graph_rebaser,
        branched_from_mover=orchestrator.branched_from_mover,
        replaced_kind_deleter=orchestrator.replaced_kind_deleter,
        clock=orchestrator.clock,
        log=orchestrator.log,
    )


def describe_rebase_that_was_not_ended(branch_name: str, failed_step: str | None = None) -> str:
    failure = f"Failed to rebase branch '{branch_name}'" + (f": {failed_step}." if failed_step else ".")
    return (
        f"{failure} The rebase could not be ended, so the branch accepts no write. The merge watcher task, which runs "
        "each minute, ends the rebase, and so does the next rebase of the branch."
    )


class RemovalStoppedError(Exception):
    """The error of a removal of the stored start times whose statement was terminated."""


def describe_stopped_removal(branch_name: str) -> str:
    return f"The removal of the stored start times of branch '{branch_name}' stopped"


class DelegatingGraphRebaser:
    """A graph rebaser that runs each pass as the graph rebaser that is given runs it."""

    def __init__(self, *, db: InfrahubDatabase, graph_rebaser: GraphRebaser) -> None:
        self.db = db
        self.graph_rebaser = graph_rebaser

    async def move(self, *, branch: Branch, at: Timestamp) -> int:
        return await self.graph_rebaser.move(branch=branch, at=at)

    async def restore(self, *, branch: Branch) -> int:
        return await self.graph_rebaser.restore(branch=branch)

    async def delete_closed_edges(self, *, branch: Branch, at: Timestamp) -> int:
        return await self.graph_rebaser.delete_closed_edges(branch=branch, at=at)

    async def remove_start_times(self, *, branch: Branch) -> int:
        return await self.graph_rebaser.remove_start_times(branch=branch)


class StoppingRemovalGraphRebaser(DelegatingGraphRebaser):
    """A graph rebaser whose removal of the stored start times stops once its first batch has committed."""

    @override
    async def remove_start_times(self, *, branch: Branch) -> int:
        await stop_removal_after_its_first_batch(db=self.db, branch=branch)
        raise RemovalStoppedError(describe_stopped_removal(branch_name=branch.name))


class MoveFailedError(Exception):
    """The error of a move of the edges that failed."""


class FailingMoveGraphRebaser(DelegatingGraphRebaser):
    """A graph rebaser whose move raises once its first batch has committed."""

    nbr_moved_edges = 0
    """The number of edges that held the rebase time as their start time when the move raised."""

    @override
    async def move(self, *, branch: Branch, at: Timestamp) -> int:
        await stop_move_after_its_first_batch(db=self.db, branch=branch, at=at)
        edges = await read_edges(db=self.db, branch_name=branch.name)
        self.nbr_moved_edges = len([edge for edge in edges.values() if edge.properties["from"] == at.to_string()])
        raise MoveFailedError("The move of the edges failed")


def replace_in_step_applier(
    build_step_applier: StepApplierBuilder,
    *,
    final_check: StepsFinalCheck | None = None,
    completion: Callable[[StepsCompletion], StepsCompletion] | None = None,
) -> StepApplierBuilder:
    """Return a builder of the same step applier, with another final check, or with a completion built from its own."""

    def build(*, branched_from: Timestamp) -> MergeSchemaStepApplier:
        applier = build_step_applier(branched_from=branched_from)
        assert isinstance(applier, MergeSchemaStepApplier)
        return MergeSchemaStepApplier(
            step_runner=applier.step_runner,
            scope_resolver=applier.scope_resolver,
            records=applier.records,
            metadata_store=applier.metadata_store,
            final_check=final_check or applier.final_check,
            completion=completion(applier.completion) if completion else applier.completion,
            schema_manager=applier.schema_manager,
            branches=applier.branches,
            clock=applier.clock,
        )

    return build


class FailingFinalCheck(StepsFinalCheck):
    """A final check that always finds a schema of one kind that is not the planned one."""

    def __init__(self, *, kind: str) -> None:
        self.kind = kind

    @override
    async def check(
        self, *, application_id: str, gate_result: MergeSchemaGateResult, step_timestamps: Sequence[Timestamp]
    ) -> None:
        raise MergeFinalCheckFailedError(outcomes=(), differing_kinds=[self.kind], step_timestamps=step_timestamps)


async def build_orchestrator_whose_removal_stops(
    db: InfrahubDatabase, default_branch: Branch, branch: Branch, cache: MemoryCache
) -> RebaseOrchestrator:
    """Build the orchestrator of a rebase whose worker stops once the first batch of its removal has committed.

    The rebase raises that it could not be ended, and leaves the branch as it is at that point. Every other collaborator is
    the one that the factory of the orchestrator builds.
    """
    orchestrator = await build_orchestrator(db=db, default_branch=default_branch, branch=branch, cache=cache)
    return replace_collaborators(
        orchestrator,
        stopped_rebase_ender=EnderOfAStoppedWorker(ender=orchestrator.stopped_rebase_ender),
        graph_rebaser=StoppingRemovalGraphRebaser(db=db, graph_rebaser=orchestrator.graph_rebaser),
    )


@dataclass(frozen=True)
class RebaseStopper:
    """Leaves a branch as a rebase that stopped at one point leaves it."""

    db: InfrahubDatabase
    default_branch: Branch
    cache: MemoryCache

    async def stop_after_the_first_batch_of_the_move(self, branch: Branch) -> None:
        """Leave the branch as a rebase that stopped before the branch moved to the rebase time."""
        await stop_rebase_after_the_first_batch_of_its_move(db=self.db, branch=branch)

    async def stop_between_two_batches_of_the_move(self, branch: Branch) -> None:
        """Rebase the branch until the first batch of the move of its edges has committed.

        The branch has not moved to the rebase time. The application of a rebase that has steps is running.
        """
        orchestrator = await self._build_orchestrator(branch=branch)
        await self._rebase_until_it_stops(
            orchestrator=replace_collaborators(
                orchestrator,
                graph_rebaser=FailingMoveGraphRebaser(db=self.db, graph_rebaser=orchestrator.graph_rebaser),
            ),
            cause=MoveFailedError,
        )

    async def stop_during_a_step(self, branch: Branch, failure: MigrationFailure) -> None:
        """Rebase the branch until the migration of the failure has written the nodes of its step."""
        with failing_migration(failure=failure):
            await self._rebase_until_it_stops(
                orchestrator=await self._build_orchestrator(branch=branch), cause=MergeSchemaStepFailedError
            )

    async def stop_during_the_removal(self, branch: Branch) -> None:
        """Rebase the branch until the first batch of the removal of the stored start times has committed.

        The branch has moved to the rebase time, and its closed edges are deleted.
        """
        await self._rebase_until_it_stops(
            orchestrator=await build_orchestrator_whose_removal_stops(
                db=self.db, default_branch=self.default_branch, branch=branch, cache=self.cache
            ),
            cause=RemovalStoppedError,
        )

    async def _build_orchestrator(self, *, branch: Branch) -> RebaseOrchestrator:
        """Build the orchestrator of a rebase whose failure is not handled, as when its worker stopped."""
        orchestrator = await build_orchestrator(
            db=self.db, default_branch=self.default_branch, branch=branch, cache=self.cache
        )
        return replace_collaborators(
            orchestrator, stopped_rebase_ender=EnderOfAStoppedWorker(ender=orchestrator.stopped_rebase_ender)
        )

    async def _rebase_until_it_stops(self, *, orchestrator: RebaseOrchestrator, cause: type[Exception]) -> None:
        branch_name = orchestrator.branch.name
        with pytest.raises(RebaseNotEndedError, match=rf"^Failed to rebase branch '{branch_name}'") as exc_info:
            await orchestrator.rebase(context=build_context(default_branch=self.default_branch), user_id=USER_ID)
        error = exc_info.value.__cause__
        assert isinstance(error, cause)
        failed_step = error.message if isinstance(error, MergeSchemaStepFailedError) else None
        assert exc_info.value.message == describe_rebase_that_was_not_ended(
            branch_name=branch_name, failed_step=failed_step
        )
