from __future__ import annotations

import asyncio
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING

from infrahub.cancellation import finish_despite_cancellation
from infrahub.core.schema_change.application_runner import error_text
from infrahub.core.schema_change.constants import (
    SCHEMA_CHANGE_STAGED_APPLY_CANCELLED_ERROR,
    SCHEMA_CHANGE_STAGED_APPLY_ENDED_ERROR,
    SCHEMA_CHANGE_STAGED_APPLY_REPLACED_ERROR,
)
from infrahub.core.schema_change.record_errors import RECORD_WRITE_ERRORS
from infrahub.core.schema_change.staging.apply_planner import RefusedStagedUpdate, UncalculatedStagedUpdate
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import BranchStatusError, StagedSchemaChangeNotFoundError
from infrahub.log import get_logger

if TYPE_CHECKING:
    from collections.abc import Callable

    from infrahub.context import InfrahubContext
    from infrahub.core.branch import Branch
    from infrahub.core.schema.update_coordinator import WorkflowMigrations
    from infrahub.core.schema_change.application_runner import SchemaUpdateExecutor
    from infrahub.core.schema_change.protocols import (
        BranchSchemaStateReader,
        BranchStateReader,
        BranchWriteChecker,
        StagedApplyAnnouncer,
        StagedApplyRecorder,
    )
    from infrahub.core.schema_change.repository import StagedSchemaChangeState, StartedApply
    from infrahub.core.schema_change.staging.apply_gate import StagedApplyGate
    from infrahub.core.schema_change.staging.apply_locks import StagedApplyLocks
    from infrahub.core.schema_change.staging.apply_planner import PlannedStagedUpdate, StagedApplyPlanner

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


@dataclass(frozen=True)
class _StartedStagedApply:
    branch: Branch
    staged: StagedSchemaChangeState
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
        schema_reader: BranchSchemaStateReader,
        planner: StagedApplyPlanner,
        recorder: StagedApplyRecorder,
        update_executor: SchemaUpdateExecutor,
        announcer: StagedApplyAnnouncer,
        clock: Callable[[], Timestamp],
    ) -> None:
        self.gate = gate
        self.locks = locks
        self.branch_reader = branch_reader
        self.status_checker = status_checker
        self.schema_reader = schema_reader
        self.planner = planner
        self.recorder = recorder
        self.update_executor = update_executor
        self.announcer = announcer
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
        """Apply the schema change staged on a branch, and record how the apply ended.

        The impact is calculated again first. An invalid schema change, or a validation that did not pass, refuses the
        apply. Otherwise the schema of the branch is updated and its migrations run, at a timestamp taken once the
        calculation ended; the schema change then becomes applied with the next version of the branch, its impact is
        deleted, and the apply is announced. An update that raises is rolled back and recorded as failed, and the
        schema change stays staged.

        A branch that does not accept the change, a branch whose staged schema change is not `schema_change_id`, and
        an earlier apply that runs or that stopped with its worker refuse the apply before any record is written.

        A cancellation of the caller does not stop the start of the apply, its update or the work after the update:
        they run to their end, then the cancellation is raised. A cancellation before the update records the apply as
        failed.

        Args:
            branch_name: The branch that the schema change is staged on.
            schema_change_id: The staged schema change that the request named.
            user_id: The user who applies the schema change.
            migrations_run: The context under which the migrations run as a workflow.
            task_id: The ID of the task that runs the apply, which the impact stores.

        Raises:
            BranchNotFoundError: When the database does not hold the branch.
            CancelledError: When the caller is cancelled.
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
        try:
            await self.status_checker.check(branch)
        except BranchStatusError as exc:
            return _refused(error=error_text(exc))
        # The registry of this worker must hold the stored schema of the branch before the update replaces it.
        await self.schema_reader.read(branch=branch)

        staged = await self._read_staged(
            branch_name=branch_name, schema_change_id=schema_change_id, holds_apply_lock=True
        )
        if isinstance(staged, UnappliedStagedChange):
            return staged
        started_at = self.clock()
        started = await self._start(branch=branch, staged=staged, at=started_at, user_id=user_id)
        if started is None:
            return _refused(error=StagedSchemaChangeNotFoundError(branch_name=branch_name).message)

        apply = _StartedStagedApply(branch=branch, staged=staged, started=started)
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
            await finish_despite_cancellation(
                self.recorder.refuse(started=started, text=plan.text, user_id=user_id),
                failure_event="Could not record the refusal of the apply of a staged schema change",
                schema_change_id=schema_change_id,
            )
            return _refused(error=plan.text)
        if isinstance(plan, UncalculatedStagedUpdate):
            await finish_despite_cancellation(
                self.recorder.fail(started=started, error=plan.error, user_id=user_id),
                failure_event="Could not record the failure of the apply of a staged schema change",
                schema_change_id=schema_change_id,
            )
            return UnappliedStagedChange(status=StagedApplyStatus.FAILED, error=plan.error)

        # A node created on the branch during the calculation must get the migrations of the update.
        update_at = self.clock()
        # A cancelled apply must still end as applied or rolled back, because nothing else rolls back a stopped update.
        return await finish_despite_cancellation(
            self._update_and_announce(
                apply=apply, update=plan, at=update_at, user_id=user_id, context=migrations_run.context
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
            self.recorder.start(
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
        update: PlannedStagedUpdate,
        at: Timestamp,
        user_id: str,
        context: InfrahubContext,
    ) -> StagedApplyResult:
        started = apply.started
        candidate = update.candidate
        try:
            # The step holds the timestamp of the update before the update can write, because the recovery of a
            # stopped apply rolls back the writes at the timestamp of its step.
            if not await self.recorder.start_update(started=started, at=at):
                return UnappliedStagedChange(
                    status=StagedApplyStatus.FAILED, error=SCHEMA_CHANGE_STAGED_APPLY_ENDED_ERROR
                )
            version = await self.recorder.resolve_version(branch=apply.branch)

            async def record_completion() -> None:
                await self.recorder.complete(started=started, version=version, applied_at=at, user_id=user_id)

            await self.update_executor.execute(
                branch=apply.branch,
                origin_schema=update.origin_schema,
                rollback_schema=update.origin_schema,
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
        # The update saves a schema and runs migrations that raise many types, and each one must end the application.
        except Exception as exc:
            log.exception(
                "The apply of a staged schema change failed",
                schema_change_id=started.schema_change_id,
                step_id=started.step_id,
            )
            await self._record_failure(started=started, error=error_text(exc), user_id=user_id)
            raise

        await self.announcer.announce_applied(
            branch=apply.branch,
            schema_change_id=started.schema_change_id,
            version=version.version,
            diff=candidate.validation.diff,
            context=context,
        )
        return AppliedStagedChange(version=version.version, schema_hash=apply.branch.active_schema_hash.main)

    async def _record_failure(self, started: StartedApply, error: str, user_id: str) -> None:
        """Record the failure of an apply whose error the caller raises, so a failure to record it is logged only."""
        try:
            recorded = await self.recorder.fail(started=started, error=error, user_id=user_id)
        except RECORD_WRITE_ERRORS:
            log.exception(
                "Could not record the failure of the apply of a staged schema change",
                schema_change_id=started.schema_change_id,
                step_id=started.step_id,
            )
            return
        if not recorded:
            log.warning(
                "The records of the apply of a staged schema change were deleted before its failure could be recorded",
                schema_change_id=started.schema_change_id,
                step_id=started.step_id,
            )


def _refused(error: str) -> UnappliedStagedChange:
    return UnappliedStagedChange(status=StagedApplyStatus.REFUSED, error=error)
