from __future__ import annotations

import asyncio
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING

from infrahub.cancellation import finish_despite_cancellation
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.schema_change.application_runner import error_text
from infrahub.core.schema_change.constants import (
    SCHEMA_CHANGE_STAGED_APPLY_CANCELLED_ERROR,
    SCHEMA_CHANGE_STAGED_APPLY_ENDED_ERROR,
    SCHEMA_CHANGE_STAGED_APPLY_REPLACED_ERROR,
)
from infrahub.core.schema_change.record_errors import RECORD_WRITE_ERRORS
from infrahub.core.schema_change.staging.apply_planner import RefusedStagedUpdate, UncalculatedStagedUpdate
from infrahub.core.schema_change.staging.apply_state import describe_stopped_apply_without_lock
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import (
    BranchStatusError,
    SchemaChangeRecordNotFoundError,
    SchemaUpdateRollbackError,
    StagedSchemaChangeNotFoundError,
)
from infrahub.log import get_logger

if TYPE_CHECKING:
    from collections.abc import Callable

    from infrahub.context import InfrahubContext
    from infrahub.core.branch import Branch
    from infrahub.core.schema.update_coordinator import WorkflowMigrations
    from infrahub.core.schema_change.application_runner import SchemaUpdateExecutor
    from infrahub.core.schema_change.protocols import (
        BranchRegistrySchemaReader,
        BranchStateReader,
        BranchWriteChecker,
        StagedApplyAnnouncer,
        StagedApplyBranchStatusWriter,
        StagedApplyStore,
    )
    from infrahub.core.schema_change.repository import StagedSchemaChangeState, StartedApply
    from infrahub.core.schema_change.staging.apply_gate import StagedApplyGate
    from infrahub.core.schema_change.staging.apply_locks import StagedApplyLocks
    from infrahub.core.schema_change.staging.apply_planner import PlannedStagedUpdate, StagedApplyPlanner
    from infrahub.core.schema_change.version_resolver import SchemaChangeVersion, SchemaChangeVersionResolver

log = get_logger()


class StagedApplyStatus(Enum):
    REFUSED = "refused"
    FAILED = "failed"


@dataclass(frozen=True)
class AppliedStagedChange:
    """The apply of the schema change staged on a branch succeeded."""

    version: int
    """The version that the applied schema change got in the history of the branch."""

    schema_hash: str
    """The schema hash of the branch after the apply."""


@dataclass(frozen=True)
class UnappliedStagedChange:
    """The apply of the schema change staged on a branch was refused or failed, and changed neither the schema nor the data."""

    status: StagedApplyStatus
    error: str
    """Why the apply was refused or failed; the application of the apply holds the same text when one was started."""


type StagedApplyResult = AppliedStagedChange | UnappliedStagedChange


@dataclass
class _ApplyingBranch:
    """The branch of an apply once it is set to applying, with whether the apply already set the status it ends with."""

    branch: Branch
    status_before: BranchStatus
    """The status that the branch takes again when the apply ends with no part of its update left in place."""

    has_ended: bool = False


@dataclass(frozen=True)
class _StartedStagedApply:
    branch: Branch
    started: StartedApply


class StagedSchemaChangeApplier:
    """Applies the schema change staged on a branch; one apply runs on a branch at a time, and no schema load runs with it."""

    def __init__(
        self,
        *,
        gate: StagedApplyGate,
        locks: StagedApplyLocks,
        branch_reader: BranchStateReader,
        status_checker: BranchWriteChecker,
        schema_reader: BranchRegistrySchemaReader,
        planner: StagedApplyPlanner,
        store: StagedApplyStore,
        version_resolver: SchemaChangeVersionResolver,
        update_executor: SchemaUpdateExecutor,
        announcer: StagedApplyAnnouncer,
        branch_status: StagedApplyBranchStatusWriter,
        clock: Callable[[], Timestamp],
    ) -> None:
        self.gate = gate
        self.locks = locks
        self.branch_reader = branch_reader
        self.status_checker = status_checker
        self.schema_reader = schema_reader
        self.planner = planner
        self.store = store
        self.version_resolver = version_resolver
        self.update_executor = update_executor
        self.announcer = announcer
        self.branch_status = branch_status
        self.clock = clock

    async def apply(
        self,
        *,
        branch_name: str,
        schema_change_id: str,
        user_id: str,
        migrations_run: WorkflowMigrations,
        task_id: str,
    ) -> StagedApplyResult:
        """Apply the staged schema change of a branch once its impact, calculated again, allows it; record how it ended.

        The next version of the branch is read and written under the global schema lock that this method holds, so no
        other schema change of the branch takes that version in between.

        Args:
            schema_change_id: The staged schema change that the request read; the apply is refused when the branch
                stages another one.
            task_id: Stored on the impact that the apply calculates.

        Raises:
            BranchNotFoundError: When the database does not hold the branch.
            CancelledError: When the caller is cancelled, once the start and the update of the apply ended; a
                cancellation before the update records the apply as failed.
            SchemaUpdateRollbackError: When the update failed and its rollback did not complete; the branch is left in
                the status apply failed, with its writes blocked, until a recovery.
            Exception: What the calculation or the update raised, after the apply is recorded as failed.

        """
        staged = await self._read_staged(
            branch_name=branch_name, schema_change_id=schema_change_id, holds_apply_lock=False
        )
        if isinstance(staged, UnappliedStagedChange):
            return staged

        async with self.locks.hold(branch_name=branch_name):
            return await self._apply(
                branch_name=branch_name,
                schema_change_id=schema_change_id,
                user_id=user_id,
                migrations_run=migrations_run,
                task_id=task_id,
            )

    async def _read_staged(
        self, branch_name: str, schema_change_id: str, holds_apply_lock: bool
    ) -> StagedSchemaChangeState | UnappliedStagedChange:
        """Return the schema change staged on the branch, or the refusal of a replaced one or of an apply that did not end."""
        gated = await self.gate.read(branch_name=branch_name, holds_apply_lock=holds_apply_lock)
        if gated is None:
            return _refused(error=StagedSchemaChangeNotFoundError(branch_name=branch_name).message)
        if gated.staged.schema_change.uuid != schema_change_id:
            return _refused(error=SCHEMA_CHANGE_STAGED_APPLY_REPLACED_ERROR.format(branch=branch_name))
        if gated.refusal is not None:
            return _refused(error=gated.refusal)
        return gated.staged

    async def _apply(
        self, branch_name: str, schema_change_id: str, user_id: str, migrations_run: WorkflowMigrations, task_id: str
    ) -> StagedApplyResult:
        branch = await self.branch_reader.get_branch(name=branch_name)
        # This apply holds the apply lock of the branch, so a branch still applying was left by a worker that stopped.
        if branch.status == BranchStatus.APPLYING:
            return _refused(error=describe_stopped_apply_without_lock(branch_name=branch_name))
        try:
            await self.status_checker.check(branch)
        except BranchStatusError as exc:
            return _refused(error=error_text(exc))
        # The registry of this worker must hold the stored schema of the branch before the update replaces it.
        await self.schema_reader.refresh_registry(branch_name=branch.name)

        staged = await self._read_staged(
            branch_name=branch_name, schema_change_id=schema_change_id, holds_apply_lock=True
        )
        if isinstance(staged, UnappliedStagedChange):
            return staged

        applying = _ApplyingBranch(branch=branch, status_before=branch.status)
        try:
            await self.branch_status.mark_applying(branch=branch)
            result = await self._apply_on_applying_branch(
                applying=applying,
                staged=staged,
                user_id=user_id,
                migrations_run=migrations_run,
                task_id=task_id,
            )
        # A worker that stops runs nothing more, while an error or a cancellation leaves the schema of the branch as it
        # was unless the apply already set the branch to apply failed.
        except (Exception, asyncio.CancelledError):
            await self._reopen(applying=applying)
            raise
        await self._reopen(applying=applying)
        return result

    async def _apply_on_applying_branch(
        self,
        applying: _ApplyingBranch,
        staged: StagedSchemaChangeState,
        user_id: str,
        migrations_run: WorkflowMigrations,
        task_id: str,
    ) -> StagedApplyResult:
        branch = applying.branch
        branch_name = branch.name
        schema_change_id = staged.schema_change.uuid
        started_at = self.clock()
        started = await self._start(branch=branch, staged=staged, at=started_at, user_id=user_id)
        if started is None:
            return _refused(error=StagedSchemaChangeNotFoundError(branch_name=branch_name).message)

        apply = _StartedStagedApply(branch=branch, started=started)
        try:
            plan = await self.planner.plan(staged=staged, at=started_at, user_id=user_id, task_id=task_id)
        except asyncio.CancelledError:
            await self._end_cancelled(started=started, user_id=user_id)
            raise
        # The calculation reads the database and runs schema code that raise many types, and each one must end the application.
        except Exception as exc:
            log.exception(
                "The calculation of the impact failed during the apply of a staged schema change",
                schema_change_id=schema_change_id,
            )
            await self._record_failure(started=started, error=error_text(exc), user_id=user_id)
            raise

        if isinstance(plan, RefusedStagedUpdate):
            refused = await finish_despite_cancellation(
                self.store.mark_staged_refused(application_id=started.application_id, text=plan.text, user_id=user_id),
                failure_event="Could not record the refusal of the apply of a staged schema change",
                schema_change_id=schema_change_id,
            )
            _warn_if_unrecorded(started=started, is_recorded=refused, status=StagedApplyStatus.REFUSED)
            return _refused(error=plan.text)
        if isinstance(plan, UncalculatedStagedUpdate):
            failed = await finish_despite_cancellation(
                self.store.mark_staged_failed(application_id=started.application_id, error=plan.error, user_id=user_id),
                failure_event="Could not record the failure of the apply of a staged schema change",
                schema_change_id=schema_change_id,
            )
            _warn_if_unrecorded(started=started, is_recorded=failed, status=StagedApplyStatus.FAILED)
            return UnappliedStagedChange(status=StagedApplyStatus.FAILED, error=plan.error)

        # A node created on the branch during the calculation must get the migrations of the update.
        update_at = self.clock()
        # A cancelled update must not leave a half-applied schema on the branch while the worker stays alive.
        return await finish_despite_cancellation(
            self._update_and_announce(
                apply=apply,
                applying=applying,
                update=plan,
                at=update_at,
                user_id=user_id,
                context=migrations_run.context,
            ),
            failure_event="The apply of a staged schema change failed after it was cancelled",
            schema_change_id=schema_change_id,
            step_id=started.step_id,
        )

    async def _start(
        self, branch: Branch, staged: StagedSchemaChangeState, at: Timestamp, user_id: str
    ) -> StartedApply | None:
        """Create the running application of the apply, or return none when the schema change is no longer staged.

        A cancellation of the caller does not stop the write. Once it ended, an application that it created is
        recorded as failed, then the cancellation is raised.

        Raises:
            CancelledError: When the caller is cancelled.

        """
        start = asyncio.create_task(
            self.store.start_staged_apply(
                schema_change_id=staged.schema_change.uuid,
                branch=branch.name,
                at=at,
                branch_schema_changed_at=Timestamp(branch.schema_changed_at) if branch.schema_changed_at else None,
                user_id=user_id,
            )
        )
        try:
            return await asyncio.shield(start)
        except asyncio.CancelledError:
            await finish_despite_cancellation(
                self._end_cancelled_start(start=start, user_id=user_id),
                failure_event="Could not record the cancellation of the apply of a staged schema change",
                schema_change_id=staged.schema_change.uuid,
            )
            raise

    async def _end_cancelled_start(self, start: asyncio.Task[StartedApply | None], user_id: str) -> None:
        started = await start
        if started is not None:
            await self._record_failure(
                started=started, error=SCHEMA_CHANGE_STAGED_APPLY_CANCELLED_ERROR, user_id=user_id
            )

    async def _end_cancelled(self, started: StartedApply, user_id: str) -> None:
        # An apply that is cancelled before its update changed nothing, so it must not be left as one whose worker stopped.
        await finish_despite_cancellation(
            self._record_failure(started=started, error=SCHEMA_CHANGE_STAGED_APPLY_CANCELLED_ERROR, user_id=user_id),
            failure_event="Could not record the cancellation of the apply of a staged schema change",
            schema_change_id=started.schema_change_id,
        )

    async def _update_and_announce(
        self,
        apply: _StartedStagedApply,
        applying: _ApplyingBranch,
        update: PlannedStagedUpdate,
        at: Timestamp,
        user_id: str,
        context: InfrahubContext,
    ) -> StagedApplyResult:
        started = apply.started
        candidate = update.candidate
        # The update changes the registry's schema object of the branch in place, so a failed update restores a copy.
        origin_schema = update.origin_schema.duplicate()
        try:
            # The step holds the timestamp of the update before the update can write, because the recovery of a
            # stopped apply rolls back the writes at the timestamp of its step.
            if not await self.store.set_staged_apply_update_at(application_id=started.application_id, at=at):
                return UnappliedStagedChange(
                    status=StagedApplyStatus.FAILED, error=SCHEMA_CHANGE_STAGED_APPLY_ENDED_ERROR
                )
            version = await self.version_resolver.resolve_next(branch=apply.branch)

            async def record_completion() -> None:
                await self._complete(started=started, version=version, applied_at=at, user_id=user_id)

            await self.update_executor.execute(
                branch=apply.branch,
                origin_schema=origin_schema,
                rollback_schema=origin_schema,
                candidate_schema=candidate.schema,
                at=at,
                context=context,
                diff=candidate.validation.diff,
                migrations=candidate.validation.migrations,
                limit=candidate.validation.diff.all,
                user_id=user_id,
                step_id=started.step_id,
                final_step=record_completion,
            )
        except SchemaUpdateRollbackError:
            log.exception(
                "The rollback of a failed apply of a staged schema change did not complete",
                schema_change_id=started.schema_change_id,
                step_id=started.step_id,
            )
            # The application stays running and its migration records keep their status, for the recovery to roll back.
            applying.has_ended = True
            await finish_despite_cancellation(
                self.branch_status.mark_apply_failed(branch=applying.branch),
                failure_event="Could not set the branch of an apply of a staged schema change to apply failed",
                branch=applying.branch.name,
            )
            raise
        # The update saves a schema and runs migrations that raise many types, and each one must end the application.
        except Exception as exc:
            log.exception(
                "The apply of a staged schema change failed",
                schema_change_id=started.schema_change_id,
                step_id=started.step_id,
            )
            await self._record_failure(started=started, error=error_text(exc), user_id=user_id)
            raise

        # Writes on the branch are accepted again before the events, whose triggers can write on it.
        await self._reopen(applying=applying)
        await self.announcer.announce_applied(
            branch=apply.branch,
            schema_change_id=started.schema_change_id,
            version=version.version,
            diff=candidate.validation.diff,
            context=context,
        )
        return AppliedStagedChange(version=version.version, schema_hash=apply.branch.active_schema_hash.main)

    async def _reopen(self, applying: _ApplyingBranch) -> None:
        """Give the branch its status from before the apply and lift the block of its writes, unless the apply already set the status it ends with."""
        if applying.has_ended:
            return
        applying.has_ended = True
        await finish_despite_cancellation(
            self.branch_status.reopen(branch=applying.branch, status=applying.status_before),
            failure_event="Could not reopen the branch of an apply of a staged schema change",
            branch=applying.branch.name,
        )

    async def _complete(
        self, started: StartedApply, version: SchemaChangeVersion, applied_at: Timestamp, user_id: str
    ) -> None:
        """Set the schema change, the step and the application to applied, with the version and its parent.

        Raises:
            SchemaChangeRecordNotFoundError: When the application is no longer the running application of the apply, or
                the parent is no longer stored.

        """
        applied = await self.store.mark_staged_applied(
            application_id=started.application_id,
            version=version.version,
            parent_id=version.parent_id,
            applied_at=applied_at,
            user_id=user_id,
        )
        if not applied:
            raise SchemaChangeRecordNotFoundError(schema_change_id=started.schema_change_id)

    async def _record_failure(self, started: StartedApply, error: str, user_id: str) -> None:
        """Record the failure of an apply whose error the caller raises, so a failure to record it is logged only."""
        try:
            failed = await self.store.mark_staged_failed(
                application_id=started.application_id, error=error, user_id=user_id
            )
        except RECORD_WRITE_ERRORS:
            log.exception(
                "Could not record the failure of the apply of a staged schema change",
                schema_change_id=started.schema_change_id,
                step_id=started.step_id,
            )
            return
        _warn_if_unrecorded(started=started, is_recorded=failed, status=StagedApplyStatus.FAILED)


def _warn_if_unrecorded(started: StartedApply, is_recorded: bool, status: StagedApplyStatus) -> None:
    if not is_recorded:
        log.warning(
            "The end of the apply of a staged schema change was not recorded, because its application is no longer "
            "running",
            schema_change_id=started.schema_change_id,
            step_id=started.step_id,
            status=status.value,
        )


def _refused(error: str) -> UnappliedStagedChange:
    return UnappliedStagedChange(status=StagedApplyStatus.REFUSED, error=error)
