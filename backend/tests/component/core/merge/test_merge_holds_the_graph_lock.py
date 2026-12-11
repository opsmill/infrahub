"""A merge holds the global graph lock until its schema steps end, so a rebase cannot run between two of them."""

from __future__ import annotations

import asyncio
import contextvars
from typing import TYPE_CHECKING

from redis.exceptions import LockNotOwnedError

from infrahub import lock
from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.context import InfrahubContext
from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.diff.repository.repository import DiffRepository
from infrahub.core.merge.builder import build_branch_merge_orchestrator
from infrahub.core.merge.conflict_gate import RefuseEveryConflictGate
from infrahub.core.merge.write_blocker import MergeWriteBlocker
from infrahub.core.schema_change.replay.step_runner import SchemaReplayStepRunner
from infrahub.dependencies.registry import get_component_registry
from infrahub.lock import GLOBAL_GRAPH_LOCK, InfrahubLock
from tests.adapters.lock.registry import RecordingLock, RecordingLockRegistry
from tests.adapters.lock.timeline import LockAction

from .helpers import build_branch_with_two_schema_changes, components_of_a_merge, orchestrator_with, step_applier_with

if TYPE_CHECKING:
    from collections.abc import Sequence

    from fast_depends import Provider

    from infrahub.core.migrations.schema.node_scope import MigrationNodeScope
    from infrahub.core.models import SchemaDiff, SchemaUpdateMigrationInfo
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.replay.step_runner import StepSchemaUpdateExecutor
    from infrahub.core.timestamp import Timestamp
    from infrahub.database import InfrahubDatabase
    from tests.adapters.lock.timeline import LockTimeline

BRANCH_NAME = "widget-finish"
USER_ID = "merge-user"
STEP_ENDED = "step ended"
REBASE_HOLDS_THE_GRAPH_LOCK = "rebase holds the graph lock"
KEY_DELETED_BY_ANOTHER_PROCESS = "Cannot release a lock that's no longer owned"


class ExecutorStartingARebase:
    """Runs each step with the executor it was built with, and during the first one starts a task that takes the graph lock as a rebase does."""

    def __init__(self, executor: StepSchemaUpdateExecutor, timeline: LockTimeline) -> None:
        self.executor = executor
        self.timeline = timeline
        self.rebase: asyncio.Task[None] | None = None

    async def execute(
        self,
        *,
        branch: Branch,
        origin_schema: SchemaBranch,
        rollback_schema: SchemaBranch,
        candidate_schema: SchemaBranch,
        at: Timestamp,
        context: InfrahubContext,
        diff: SchemaDiff,
        migrations: list[SchemaUpdateMigrationInfo],
        limit: list[str],
        user_id: str,
        manage_rollback: bool,
        step_id: str,
        node_scope: MigrationNodeScope,
        operation_ats: Sequence[Timestamp],
    ) -> str:
        if self.rebase is None:
            # A rebase runs in a flow of its own, so it does not share the merge task's hold of the lock.
            self.rebase = asyncio.create_task(self._rebase(), context=contextvars.Context())
            # Lets the rebase reach the lock before the step writes.
            await asyncio.sleep(0)
        schema_hash = await self.executor.execute(
            branch=branch,
            origin_schema=origin_schema,
            rollback_schema=rollback_schema,
            candidate_schema=candidate_schema,
            at=at,
            context=context,
            diff=diff,
            migrations=migrations,
            limit=limit,
            user_id=user_id,
            manage_rollback=manage_rollback,
            step_id=step_id,
            node_scope=node_scope,
            operation_ats=operation_ats,
        )
        self.timeline.checkpoint(STEP_ENDED)
        return schema_hash

    async def _rebase(self) -> None:
        async with lock.registry.global_graph_lock():
            self.timeline.checkpoint(REBASE_HOLDS_THE_GRAPH_LOCK)


async def test_rebase_that_starts_during_a_step_takes_the_graph_lock_after_the_merge_ends(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    dependency_provider: Provider,
    recording_lock_timeline: LockTimeline,
) -> None:
    await build_branch_with_two_schema_changes(db=db, default_branch=default_branch, branch_name=BRANCH_NAME)
    source_branch = await Branch.get_by_name(db=db, name=BRANCH_NAME)
    diff_repository = await get_component_registry().get_component(DiffRepository, db=db, branch=source_branch)

    async with components_of_a_merge(db=db, dependency_provider=dependency_provider):
        orchestrator = await build_branch_merge_orchestrator(
            db=db,
            source_branch=source_branch,
            destination_branch=default_branch,
            conflict_gate=RefuseEveryConflictGate(diff_reader=diff_repository),
        )
        step_runner = orchestrator.schema_step_applier.step_runner
        executor = ExecutorStartingARebase(executor=step_runner.executor, timeline=recording_lock_timeline)
        orchestrator = orchestrator_with(
            orchestrator,
            schema_step_applier=step_applier_with(
                orchestrator.schema_step_applier,
                step_runner=SchemaReplayStepRunner(
                    candidate_builder=step_runner.candidate_builder,
                    executor=executor,
                    migration_runner=step_runner.migration_runner,
                    step_records=step_runner.step_records,
                    schema_manager=step_runner.schema_manager,
                ),
            ),
        )
        await orchestrator.merge(
            context=InfrahubContext.init(
                branch=default_branch, account=AccountSession(account_id=USER_ID, auth_type=AuthType.NONE)
            )
        )
        assert executor.rebase is not None
        await asyncio.wait_for(executor.rebase, timeout=30)

    assert (await Branch.get_by_name(db=db, name=BRANCH_NAME)).status is BranchStatus.MERGED
    graph_lock_events = [
        event.label or event.action.value
        for event in recording_lock_timeline.events
        if event.name == GLOBAL_GRAPH_LOCK or event.action == LockAction.CHECKPOINT
    ]
    assert graph_lock_events == [
        LockAction.WAIT.value,
        LockAction.ACQUIRE.value,
        LockAction.WAIT.value,
        STEP_ENDED,
        STEP_ENDED,
        LockAction.RELEASE.value,
        LockAction.ACQUIRE.value,
        REBASE_HOLDS_THE_GRAPH_LOCK,
        LockAction.RELEASE.value,
    ]


class GraphLockDeletedByAnotherProcess(RecordingLock):
    """A graph lock whose last release frees it, then raises the error of a key that another process deleted."""

    async def release(self) -> None:
        last_release = self._recursion_var.get() == 1
        await super().release()
        if last_release:
            raise LockNotOwnedError(KEY_DELETED_BY_ANOTHER_PROCESS)


class GraphLockDeletedByAnotherProcessRegistry(RecordingLockRegistry):
    def _create_lock(self, name: str, in_multi: bool, metrics: bool, ttl: int | None) -> InfrahubLock:
        if name != GLOBAL_GRAPH_LOCK:
            return super()._create_lock(name=name, in_multi=in_multi, metrics=metrics, ttl=ttl)
        return GraphLockDeletedByAnotherProcess(
            name=name,
            connection=self.connection,
            in_multi=in_multi,
            metrics=metrics,
            ttl=ttl,
            timeline=self.timeline,
            gates=self.gates,
        )


async def test_merge_whose_graph_lock_key_another_process_deleted_ends_merged(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    dependency_provider: Provider,
    recording_lock_timeline: LockTimeline,
) -> None:
    branch_name = "widget-finish-deleted-lock"
    await build_branch_with_two_schema_changes(db=db, default_branch=default_branch, branch_name=branch_name)
    source_branch = await Branch.get_by_name(db=db, name=branch_name)
    diff_repository = await get_component_registry().get_component(DiffRepository, db=db, branch=source_branch)
    lock.registry = GraphLockDeletedByAnotherProcessRegistry(timeline=recording_lock_timeline)

    async with components_of_a_merge(db=db, dependency_provider=dependency_provider) as components:
        orchestrator = await build_branch_merge_orchestrator(
            db=db,
            source_branch=source_branch,
            destination_branch=default_branch,
            conflict_gate=RefuseEveryConflictGate(diff_reader=diff_repository),
        )
        await orchestrator.merge(
            context=InfrahubContext.init(
                branch=default_branch, account=AccountSession(account_id=USER_ID, auth_type=AuthType.NONE)
            )
        )
        protection = await MergeWriteBlocker(cache=components.cache).get()

    assert (await Branch.get_by_name(db=db, name=branch_name)).status is BranchStatus.MERGED
    assert protection is None
