from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Protocol, override

from infrahub.core.schema_change.enums import SchemaChangeMigrationStatus, SchemaChangeStepStatus
from infrahub.core.schema_change.migration_recorder import MigrationRecorder
from infrahub.core.schema_change.record_errors import RECORD_WRITE_ERRORS
from infrahub.exceptions import SchemaChangeStepNotRunningError
from infrahub.log import get_logger

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.migrations.schema.models import SchemaMigrationPathResponseData
    from infrahub.core.models import SchemaUpdateMigrationInfo

log = get_logger()


class MigrationRecordStore(Protocol):
    async def get_step_status(self, *, step_id: str) -> SchemaChangeStepStatus | None: ...

    async def set_migration_records_status(
        self,
        *,
        step_id: str,
        positions: Sequence[int],
        status: SchemaChangeMigrationStatus,
        nbr_migrations_executed: int | None,
        errors: Sequence[str],
    ) -> bool: ...


class ApplicationMigrationRecorder(MigrationRecorder):
    """Keep the status of the migration record of each migration of a step of a schema application, identified by its position.

    The records are created, waiting, before the migrations are submitted. A migration runs only once its record is
    running, so a recovery that reads the records sees every migration that may write. An end status that cannot be
    written is logged and the record keeps its earlier status, so the migrations go on.
    """

    def __init__(self, store: MigrationRecordStore, step_id: str) -> None:
        self.store = store
        self.step_id = step_id
        # The migrations run concurrently, and the store's database session runs one query at a time.
        self._write_lock = asyncio.Lock()

    @override
    async def register(self, *, migrations: Sequence[SchemaUpdateMigrationInfo]) -> None:
        """Check that the step still runs, because its update may have ended while the migrations waited for a worker.

        Raises:
            SchemaChangeStepNotRunningError: When the step is not running or not stored.
            Exception: The error of the read of the status, as it is, so no migration runs unchecked.

        """
        async with self._write_lock:
            status = await self.store.get_step_status(step_id=self.step_id)
        if status is not SchemaChangeStepStatus.RUNNING:
            raise SchemaChangeStepNotRunningError(step_id=self.step_id)

    @override
    async def migration_started(self, *, position: int) -> None:
        """Set the record of the migration to running.

        Raises:
            SchemaChangeStepNotRunningError: When the step is no longer running, before the migration writes.
            Exception: The error of the write after its retries, as it is, so the migration does not run unrecorded.

        """
        step_running = await self._write_status(
            position=position, status=SchemaChangeMigrationStatus.RUNNING, nbr_migrations_executed=None, errors=[]
        )
        if not step_running:
            raise SchemaChangeStepNotRunningError(step_id=self.step_id)

    @override
    async def migration_ended(self, *, position: int, result: SchemaMigrationPathResponseData) -> None:
        """Set the record of the migration to applied, or to failed when the result holds errors.

        A write that fails after its retries is logged, and the record keeps the status running.

        Raises:
            SchemaChangeStepNotRunningError: When the step is no longer running; the record keeps the status that
                ended it.

        """
        try:
            step_running = await self._write_status(
                position=position,
                status=SchemaChangeMigrationStatus.FAILED if result.errors else SchemaChangeMigrationStatus.APPLIED,
                nbr_migrations_executed=result.nbr_migrations_executed,
                errors=result.errors,
            )
        except RECORD_WRITE_ERRORS:
            log.warning(
                "Could not update the migration record of a migration",
                step_id=self.step_id,
                position=position,
                exc_info=True,
            )
            return
        if not step_running:
            raise SchemaChangeStepNotRunningError(step_id=self.step_id)

    async def _write_status(
        self,
        *,
        position: int,
        status: SchemaChangeMigrationStatus,
        nbr_migrations_executed: int | None,
        errors: Sequence[str],
    ) -> bool:
        async with self._write_lock:
            return await self.store.set_migration_records_status(
                step_id=self.step_id,
                positions=[position],
                status=status,
                nbr_migrations_executed=nbr_migrations_executed,
                errors=errors,
            )
