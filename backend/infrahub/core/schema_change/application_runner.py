from __future__ import annotations

import asyncio
import contextlib
from typing import TYPE_CHECKING, Protocol

import anyio

from infrahub.core.schema_change.record_errors import RECORD_WRITE_ERRORS
from infrahub.exceptions import Error
from infrahub.log import get_logger

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.context import InfrahubContext
    from infrahub.core.branch import Branch
    from infrahub.core.models import SchemaDiff, SchemaUpdateMigrationInfo
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema.update_coordinator import MigrationsRun, SchemaUpdateFinalStep
    from infrahub.core.schema_change.candidate import SchemaCandidate
    from infrahub.core.schema_change.enums import SchemaChangeSource
    from infrahub.core.schema_change.operations import SchemaOperation
    from infrahub.core.schema_change.recorder import SchemaChangeRecording
    from infrahub.core.timestamp import Timestamp

log = get_logger()


class ApplicationRecorder(Protocol):
    async def start(
        self,
        *,
        branch: Branch,
        operations: Sequence[SchemaOperation],
        at: Timestamp,
        user_id: str,
        source: SchemaChangeSource,
    ) -> SchemaChangeRecording: ...

    async def complete(self, *, recording: SchemaChangeRecording, branch: Branch, user_id: str) -> None: ...

    async def fail(self, *, recording: SchemaChangeRecording, error: str, user_id: str) -> bool: ...


class SchemaUpdateExecutor(Protocol):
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
    ) -> str: ...


def error_text(exc: Exception) -> str:
    """Return the text of an error to show to a user, or the name of its class when it has no text."""
    # An Infrahub error can hold its text in `message` alone, which leaves `str()` empty.
    if isinstance(exc, Error) and exc.message:
        return exc.message
    return str(exc) or type(exc).__name__


class SchemaChangeApplicationRunner:
    """Apply a candidate schema to a branch as a new schema change, and keep its records in step with the result."""

    def __init__(self, recorder: ApplicationRecorder, executor: SchemaUpdateExecutor) -> None:
        self.recorder = recorder
        self.executor = executor

    async def run(
        self,
        *,
        branch: Branch,
        origin_schema: SchemaBranch,
        candidate: SchemaCandidate,
        at: Timestamp,
        user_id: str,
        source: SchemaChangeSource,
        migrations_run: MigrationsRun,
    ) -> str:
        """Record a running schema change, apply the candidate at `at`, then record the schema change as applied.

        The schema change is recorded as applied as the last step of the update, so a failure to record it rolls the
        update back. When the update raises, the schema change is recorded as failed with the text of the error, and
        the same exception is raised again; a failure to record that is logged. When the load is cancelled after the
        schema change is created, the update and the record of its result run to their end, the cancellation is raised
        afterwards, and an error of the update is logged.

        A candidate without operations is applied without storing a schema change, and a warning names the branch.
        Once the schema change is stored, a warning names each migration that has no cause, with the schema change ID.

        Returns:
            The schema hash of the branch after the update.

        Raises:
            CancelledError: When the load is cancelled.

        """
        if not candidate.operations:
            # A schema change needs an operation, and a load must not fail because its operations missed a change.
            log.warning(
                "Applying a schema change that has no operation, without recording it",
                branch=branch.name,
                diff=candidate.validation.diff.all,
            )
            return await self._execute(
                branch=branch,
                origin_schema=origin_schema,
                candidate=candidate,
                at=at,
                migrations_run=migrations_run,
                user_id=user_id,
                step_id=None,
                final_step=None,
            )

        recording = await self.recorder.start(
            branch=branch, operations=candidate.operations, at=at, user_id=user_id, source=source
        )
        self._warn_about_migrations_without_cause(
            branch=branch, candidate=candidate, schema_change_id=recording.schema_change_id
        )

        # A cancelled load must still end as applied or rolled back, because a merge replays only applied changes.
        update = asyncio.create_task(
            self._apply_recorded(
                branch=branch,
                origin_schema=origin_schema,
                candidate=candidate,
                at=at,
                migrations_run=migrations_run,
                user_id=user_id,
                recording=recording,
            )
        )
        try:
            return await asyncio.shield(update)
        except asyncio.CancelledError:
            await self._wait_for_cancelled_update(update=update, recording=recording)
            raise

    async def _apply_recorded(
        self,
        *,
        branch: Branch,
        origin_schema: SchemaBranch,
        candidate: SchemaCandidate,
        at: Timestamp,
        migrations_run: MigrationsRun,
        user_id: str,
        recording: SchemaChangeRecording,
    ) -> str:
        async def record_completion() -> None:
            await self.recorder.complete(recording=recording, branch=branch, user_id=user_id)

        try:
            return await self._execute(
                branch=branch,
                origin_schema=origin_schema,
                candidate=candidate,
                at=at,
                migrations_run=migrations_run,
                user_id=user_id,
                step_id=recording.step_id,
                final_step=record_completion,
            )
        except Exception as exc:
            await self._record_failure(recording=recording, error=error_text(exc), user_id=user_id)
            raise

    @staticmethod
    async def _wait_for_cancelled_update(*, update: asyncio.Task[str], recording: SchemaChangeRecording) -> None:
        # An anyio 4 cancel scope cancels again at every await; the shield stops that from waking this loop each time.
        with anyio.CancelScope(shield=True):
            while not update.done():
                with contextlib.suppress(asyncio.CancelledError):
                    await asyncio.wait({update})
        error = update.exception()
        if error is not None:
            log.error(
                "The schema load failed after it was cancelled",
                schema_change_id=recording.schema_change_id,
                step_id=recording.step_id,
                exc_info=error,
            )

    def _warn_about_migrations_without_cause(
        self, *, branch: Branch, candidate: SchemaCandidate, schema_change_id: str
    ) -> None:
        for migration in candidate.validation.migrations:
            if not migration.causes:
                log.warning(
                    "A migration of the schema change has no recorded cause",
                    branch=branch.name,
                    schema_change_id=schema_change_id,
                    migration_name=migration.migration_name,
                    schema_path=migration.path.get_path(),
                )

    async def _execute(
        self,
        *,
        branch: Branch,
        origin_schema: SchemaBranch,
        candidate: SchemaCandidate,
        at: Timestamp,
        migrations_run: MigrationsRun,
        user_id: str,
        step_id: str | None,
        final_step: SchemaUpdateFinalStep | None,
    ) -> str:
        return await self.executor.execute(
            branch=branch,
            origin_schema=origin_schema,
            rollback_schema=origin_schema,
            candidate_schema=candidate.schema,
            at=at,
            context=migrations_run.context,
            diff=candidate.validation.diff,
            migrations=candidate.validation.migrations,
            limit=candidate.validation.diff.all,
            user_id=user_id,
            step_id=step_id,
            final_step=final_step,
        )

    async def _record_failure(self, *, recording: SchemaChangeRecording, error: str, user_id: str) -> None:
        try:
            recorded = await self.recorder.fail(recording=recording, error=error, user_id=user_id)
        except RECORD_WRITE_ERRORS:
            log.exception(
                "Could not record the failure of a schema change",
                schema_change_id=recording.schema_change_id,
                step_id=recording.step_id,
            )
            return
        if not recorded:
            log.warning(
                "The records of the schema change were deleted before its failure could be recorded",
                schema_change_id=recording.schema_change_id,
                step_id=recording.step_id,
            )
