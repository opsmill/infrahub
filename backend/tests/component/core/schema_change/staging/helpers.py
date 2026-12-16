from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, override

from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.constants import SYSTEM_USER_ID
from infrahub.core.initialization import create_branch
from infrahub.core.rollback import GraphRollbacker
from infrahub.core.schema_change.application_runner import SchemaUpdateExecutor
from infrahub.core.schema_change.constants import (
    SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE,
    SCHEMA_CHANGE_STAGED_IMPACT_LOCK_NAMESPACE,
)
from infrahub.core.schema_change.enums import SchemaChangeMigrationStatus
from infrahub.core.schema_change.factory import build_schema_change_repository
from infrahub.core.schema_change.protocols import BranchStateReader, MigrationCounter
from infrahub.core.schema_change.staging.apply_branch_status import StoredStagedApplyBranchStatusWriter
from infrahub.core.schema_change.staging.apply_write_blocker import StagedApplyWriteBlocker
from infrahub.core.timestamp import Timestamp
from infrahub.lock import GLOBAL_SCHEMA_LOCK, get_lock_cache_key
from tests.component.core.merge.helpers import WorkerStoppedError
from tests.component.core.schema_change.helpers import STOPPED_APPLY_AGE_HOURS, stage_with_completed_impact
from tests.helpers.schema_change import build_seeded_operations

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.context import InfrahubContext
    from infrahub.core.migrations.query.selection import MigrationKindCount
    from infrahub.core.models import SchemaDiff, SchemaUpdateMigrationInfo
    from infrahub.core.query.rollback import RollbackScope
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema.update_coordinator import SchemaUpdateFinalStep
    from infrahub.database import InfrahubDatabase
    from tests.adapters.cache import MemoryCache

STOPPED_WORKER_ID = "task-worker-stopped"
SEEDED_NBR_OPERATIONS = 2


async def _stop_the_worker() -> None:
    raise WorkerStoppedError


class UpdateExecutorThatStopsBeforeTheFinalStep(SchemaUpdateExecutor):
    """Saves the schema and runs the migrations of the update with its executor, then stops the worker before the final step."""

    def __init__(self, executor: SchemaUpdateExecutor) -> None:
        self.executor = executor

    async def execute(
        self,
        *,
        branch: Branch,
        origin_schema: SchemaBranch,
        rollback_schema: SchemaBranch,
        candidate_schema: SchemaBranch,
        at: Timestamp,
        context: InfrahubContext | None,
        diff: SchemaDiff,
        migrations: list[SchemaUpdateMigrationInfo],
        limit: list[str],
        user_id: str,
        step_id: str | None,
        final_step: SchemaUpdateFinalStep | None,
    ) -> str:
        return await self.executor.execute(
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
            step_id=step_id,
            final_step=_stop_the_worker,
        )


class MigrationCounterThatStops(MigrationCounter):
    """Stops the worker when the calculation of the impact counts the nodes of the migrations."""

    async def count(
        self,
        *,
        branch: Branch,
        previous_schema: SchemaBranch,
        new_schema: SchemaBranch,
        migrations: Sequence[SchemaUpdateMigrationInfo],
        at: Timestamp,
    ) -> list[tuple[MigrationKindCount, ...]]:
        raise WorkerStoppedError


class BranchReaderThatEndsTheApply(BranchStateReader):
    """Ends the running apply as failed with `error` before it reads the branch, as a recovery that runs at the same time does."""

    def __init__(self, *, db: InfrahubDatabase, application_id: str, error: str) -> None:
        self.db = db
        self.application_id = application_id
        self.error = error

    async def get_branch(self, *, name: str) -> Branch:
        ended = await build_schema_change_repository(db=self.db).mark_staged_failed(
            application_id=self.application_id, error=self.error, user_id=SYSTEM_USER_ID
        )
        assert ended, f"The application {self.application_id} was not running"
        return await Branch.get_by_name(db=self.db, name=name)


class BranchReaderThatStartsAMigration(BranchStateReader):
    """Sets the first migration record of the step to running before it reads the branch, as a migration that starts at the same time does."""

    def __init__(self, *, db: InfrahubDatabase, step_id: str) -> None:
        self.db = db
        self.step_id = step_id

    async def get_branch(self, *, name: str) -> Branch:
        started = await build_schema_change_repository(db=self.db).set_migration_records_status(
            step_id=self.step_id,
            positions=[0],
            status=SchemaChangeMigrationStatus.RUNNING,
            nbr_migrations_executed=None,
            errors=[],
        )
        assert started, f"The step {self.step_id} was not running"
        return await Branch.get_by_name(db=self.db, name=name)


class RollbackerThatEndsTheApply(GraphRollbacker):
    """Ends the running apply as failed with `error` once it rolled back, as a recovery that runs at the same time does."""

    def __init__(self, *, db: InfrahubDatabase, application_id: str, error: str) -> None:
        super().__init__(db=db)
        self.application_id = application_id
        self.error = error

    @override
    async def rollback(self, target_branch: Branch, ats: Sequence[Timestamp], scope: RollbackScope) -> None:
        await super().rollback(target_branch=target_branch, ats=ats, scope=scope)
        ended = await build_schema_change_repository(db=self.db).mark_staged_failed(
            application_id=self.application_id, error=self.error, user_id=SYSTEM_USER_ID
        )
        assert ended, f"The application {self.application_id} was not running"


def lock_token(worker_id: str, requested_at: Timestamp | None = None) -> str:
    """Return the token that a lock holds while the worker holds it, asked for at `requested_at` or now when none."""
    return f"{(requested_at or Timestamp()).to_string()}::{worker_id}"


async def block_branch_for_an_apply(
    *, db: InfrahubDatabase, cache: MemoryCache, branch_name: str, status: BranchStatus
) -> None:
    """Give the branch the status of an apply that did not end, with the write block of that status."""
    writer = StoredStagedApplyBranchStatusWriter(db=db, write_blocker=StagedApplyWriteBlocker(cache=cache))
    branch = await Branch.get_by_name(db=db, name=branch_name)
    if status == BranchStatus.APPLY_FAILED:
        await writer.mark_apply_failed(branch=branch)
    else:
        await writer.mark_applying(branch=branch)


async def hold_apply_locks(*, cache: MemoryCache, branch_name: str, worker_id: str, requested_at: Timestamp) -> None:
    """Hold the impact and apply locks of the branch and the global schema lock for the worker."""
    for key in (
        get_lock_cache_key(name=branch_name, namespace=SCHEMA_CHANGE_STAGED_IMPACT_LOCK_NAMESPACE),
        get_lock_cache_key(name=branch_name, namespace=SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE),
        get_lock_cache_key(name=GLOBAL_SCHEMA_LOCK),
    ):
        await cache.set(key=key, value=lock_token(worker_id, requested_at=requested_at))


@dataclass(frozen=True)
class SeededApply:
    branch_name: str
    schema_change_id: str
    application_id: str
    step_id: str


async def seed_stopped_apply(
    *,
    db: InfrahubDatabase,
    cache: MemoryCache,
    branch_name: str,
    lock_holder: str | None,
    branch_status: BranchStatus = BranchStatus.APPLYING,
) -> SeededApply:
    """Leave a running apply, started an hour ago, on a new branch in `branch_status`.

    Its apply lock is held by `lock_holder`, which asked for it when the apply started, or by no worker when none.
    """
    await create_branch(db=db, branch_name=branch_name)
    await block_branch_for_an_apply(db=db, cache=cache, branch_name=branch_name, status=branch_status)
    staged = await stage_with_completed_impact(
        db=db, branch=branch_name, operations=build_seeded_operations(nbr_operations=SEEDED_NBR_OPERATIONS)
    )
    started_at = Timestamp().subtract(hours=STOPPED_APPLY_AGE_HOURS)
    started = await build_schema_change_repository(db=db).start_staged_apply(
        schema_change_id=staged.schema_change_id,
        branch=branch_name,
        at=started_at,
        branch_schema_changed_at=None,
        user_id=SYSTEM_USER_ID,
    )
    assert started is not None
    if lock_holder is not None:
        await cache.set(
            key=get_lock_cache_key(name=branch_name, namespace=SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE),
            value=lock_token(lock_holder, requested_at=started_at),
        )
    return SeededApply(
        branch_name=branch_name,
        schema_change_id=staged.schema_change_id,
        application_id=started.application_id,
        step_id=started.step_id,
    )
