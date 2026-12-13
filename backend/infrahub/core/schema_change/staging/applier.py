from __future__ import annotations

import asyncio
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING

from infrahub.cancellation import finish_despite_cancellation
from infrahub.core.schema_change.application_runner import error_text
from infrahub.core.schema_change.constants import (
    SCHEMA_CHANGE_STAGED_APPLY_CANCELLED_ERROR,
    SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE,
    SCHEMA_CHANGE_STAGED_APPLY_NOT_CALCULATED_ERROR,
)
from infrahub.core.schema_change.enums import SchemaChangeValidationResult
from infrahub.core.schema_change.record_errors import RECORD_WRITE_ERRORS
from infrahub.core.schema_change.staging.apply_state import StagedApplyState
from infrahub.core.timestamp import Timestamp
from infrahub.events import EventMeta
from infrahub.events.schema_change_action import SchemaChangeAppliedEvent
from infrahub.exceptions import BranchStatusError, StagedSchemaChangeNotFoundError
from infrahub.log import get_logger

if TYPE_CHECKING:
    from infrahub.context import InfrahubContext
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema.update_coordinator import WorkflowMigrations
    from infrahub.core.schema_change.application_runner import SchemaUpdateExecutor
    from infrahub.core.schema_change.candidate import SchemaCandidate
    from infrahub.core.schema_change.protocols import (
        ApplyStateReader,
        BranchSchemaStateReader,
        BranchStateReader,
        BranchWriteChecker,
        ImpactCalculator,
        SchemaUpdateAnnouncer,
        StagedApplyRecorder,
        StagedImpactStore,
        StagedSchemaChangeReader,
    )
    from infrahub.core.schema_change.repository import StagedSchemaChangeState, StartedApply
    from infrahub.core.schema_change.staging.calculator import StagedImpactOutcome
    from infrahub.lock import InfrahubLockRegistry
    from infrahub.services.adapters.event import InfrahubEventService

log = get_logger()

APPLY_REFUSED_BY_VALIDATIONS_ADVICE = "Fix the nodes that fail these validations, and apply again."
APPLY_REFUSED_AS_INVALID_ADVICE = "Stage the schema change again."


def build_running_apply_text(branch_name: str) -> str:
    return f"An apply of the schema change staged on branch '{branch_name}' is running."


def build_stopped_apply_text(branch_name: str) -> str:
    return (
        f"An apply of the schema change staged on branch '{branch_name}' stopped before it ended. "
        f"Run 'infrahub recover apply {branch_name}' before the schema change is applied again."
    )


def build_apply_refusal_text(*, staged: StagedSchemaChangeState, outcome: StagedImpactOutcome) -> str | None:
    """Return why the impact of a staged schema change refuses its apply, or none when it refuses nothing.

    An invalid schema change gives one line for each operation that no longer fits the schema of the branch, for the
    error of the schema that the operations produce and for the refusal of the planned step. A valid one gives one
    line for each validation that did not pass, with the total of its failing nodes. Lines with the same text are
    listed once, and a last line tells the user what to do. The text holds no value of a node and no error of a
    validation.
    """
    invalid_lines = [
        f"Operation {problem.position + 1} of the staged schema change no longer fits the schema of the branch: "
        f"{problem.reason.value}."
        for problem in outcome.invalid_operations
    ]
    if outcome.schema_error is not None:
        invalid_lines.append(f"The schema that the staged schema change produces is not valid: {outcome.schema_error}")
    if outcome.step is not None and outcome.step.refusal is not None:
        invalid_lines.append(outcome.step.refusal)
    if invalid_lines:
        return "\n".join(dict.fromkeys([*invalid_lines, APPLY_REFUSED_AS_INVALID_ADVICE]))

    validation_lines = [
        validation.describe(operations=staged.operations)
        for validation in outcome.validations
        if validation.result != SchemaChangeValidationResult.PASSED
    ]
    if validation_lines:
        return "\n".join(dict.fromkeys([*validation_lines, APPLY_REFUSED_BY_VALIDATIONS_ADVICE]))
    return None


class StagedApplyStatus(Enum):
    APPLIED = "applied"
    REFUSED = "refused"
    FAILED = "failed"


@dataclass(frozen=True)
class StagedApplyResult:
    """How the apply of the schema change staged on a branch ended."""

    status: StagedApplyStatus
    schema_change_id: str | None
    """The staged schema change; none when the branch holds none."""

    error: str | None = None
    """Why the apply was refused or failed; the application of the apply holds the same text when one was started."""

    version: int | None = None
    """The version that the applied schema change got in the history of the branch."""

    schema_hash: str | None = None
    """The schema hash of the branch after the apply."""


@dataclass(frozen=True)
class _StartedStagedApply:
    branch: Branch
    staged: StagedSchemaChangeState
    started: StartedApply
    at: Timestamp
    """The timestamp of the graph writes of the apply."""


@dataclass(frozen=True)
class _PlannedUpdate:
    origin_schema: SchemaBranch
    """The schema of the branch before the apply, which a failed update restores."""

    candidate: SchemaCandidate


class StagedSchemaChangeApplier:
    """Applies the schema change staged on a branch; one apply runs on a branch at a time, and no schema load runs with it."""

    def __init__(
        self,
        *,
        schema_changes: StagedSchemaChangeReader,
        apply_state_reader: ApplyStateReader,
        branch_reader: BranchStateReader,
        status_checker: BranchWriteChecker,
        schema_reader: BranchSchemaStateReader,
        impacts: StagedImpactStore,
        calculator: ImpactCalculator,
        recorder: StagedApplyRecorder,
        update_executor: SchemaUpdateExecutor,
        after_update: SchemaUpdateAnnouncer,
        event_service: InfrahubEventService,
        lock_registry: InfrahubLockRegistry,
    ) -> None:
        self.schema_changes = schema_changes
        self.apply_state_reader = apply_state_reader
        self.branch_reader = branch_reader
        self.status_checker = status_checker
        self.schema_reader = schema_reader
        self.impacts = impacts
        self.calculator = calculator
        self.recorder = recorder
        self.update_executor = update_executor
        self.after_update = after_update
        self.event_service = event_service
        self.lock_registry = lock_registry

    async def apply(
        self, *, branch_name: str, user_id: str, migrations_run: WorkflowMigrations, task_id: str
    ) -> StagedApplyResult:
        """Apply the schema change staged on a branch, and record how the apply ended.

        The impact is calculated again first. An invalid schema change, or a validation that did not pass, refuses the
        apply. Otherwise the schema of the branch is updated and its migrations run; the schema change then becomes
        applied with the next version of the branch, its impact is deleted, and the applied event is sent as the
        parent of the schema update event. An update that raises is rolled back and recorded as failed, and the
        schema change stays staged.

        A branch that does not accept the change, a branch with no staged schema change, and an earlier apply that
        runs or that stopped with its worker refuse the apply before any record is written.

        Once the update starts, a cancellation of the caller does not stop it or the work after it: they run to their
        end, then the cancellation is raised. A cancellation before the update records the apply as failed.

        Args:
            branch_name: The branch that the schema change is staged on.
            user_id: The user who applies the schema change.
            migrations_run: The context under which the migrations run as a workflow.
            task_id: The ID of the task that runs the apply, which the impact stores.

        Raises:
            BranchNotFoundError: When the database does not hold the branch.
            CancelledError: When the caller is cancelled.
            Exception: What the calculation or the update raised, after the apply is recorded as failed.

        """
        staged = await self._read_staged(branch_name=branch_name, holds_apply_lock=False)
        if isinstance(staged, StagedApplyResult):
            return staged

        apply_lock = self.lock_registry.get(name=branch_name, namespace=SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE)
        async with apply_lock, self.lock_registry.global_schema_lock():
            return await self._apply(
                branch_name=branch_name, user_id=user_id, migrations_run=migrations_run, task_id=task_id
            )

    async def _read_staged(
        self, branch_name: str, holds_apply_lock: bool
    ) -> StagedSchemaChangeState | StagedApplyResult:
        """Return the schema change staged on the branch, or the refusal of a branch with none or with an apply that did not end."""
        staged = await self.schema_changes.get_staged_schema_change(branch=branch_name)
        if staged is None:
            return _refused_without_staged_change(branch_name=branch_name)
        if staged.running_apply_started_at is None:
            return staged
        state = StagedApplyState.STOPPED
        # No other apply can run under the apply lock, so there a running application is one that its worker left.
        if not holds_apply_lock:
            state = await self.apply_state_reader.read(
                branch=branch_name, running_apply_started_at=staged.running_apply_started_at, now=Timestamp()
            )
        match state:
            case StagedApplyState.NONE:
                return staged
            case StagedApplyState.RUNNING:
                error = build_running_apply_text(branch_name=branch_name)
            case StagedApplyState.STOPPED:
                error = build_stopped_apply_text(branch_name=branch_name)
        return _refused(schema_change_id=staged.schema_change.uuid, error=error)

    async def _apply(
        self, branch_name: str, user_id: str, migrations_run: WorkflowMigrations, task_id: str
    ) -> StagedApplyResult:
        branch = await self.branch_reader.get_branch(name=branch_name)
        try:
            await self.status_checker.check(branch)
        except BranchStatusError as exc:
            return _refused(schema_change_id=None, error=error_text(exc))
        # The registry of this worker must hold the stored schema of the branch before the update replaces it.
        await self.schema_reader.read(branch=branch)

        staged = await self._read_staged(branch_name=branch_name, holds_apply_lock=True)
        if isinstance(staged, StagedApplyResult):
            return staged
        at = Timestamp()
        started = await self.recorder.start(
            schema_change_id=staged.schema_change.uuid,
            branch=branch_name,
            at=at,
            branch_schema_changed_at=Timestamp(branch.schema_changed_at) if branch.schema_changed_at else None,
            user_id=user_id,
        )
        if started is None:
            return _refused_without_staged_change(branch_name=branch_name)

        return await self._apply_started(
            apply=_StartedStagedApply(branch=branch, staged=staged, started=started, at=at),
            user_id=user_id,
            migrations_run=migrations_run,
            task_id=task_id,
        )

    async def _apply_started(
        self, apply: _StartedStagedApply, user_id: str, migrations_run: WorkflowMigrations, task_id: str
    ) -> StagedApplyResult:
        schema_change_id = apply.started.schema_change_id
        try:
            update = await self._plan_update(apply=apply, user_id=user_id, task_id=task_id)
        except asyncio.CancelledError:
            # An apply that is cancelled before its update changed nothing, so it must not be left as one whose worker stopped.
            await finish_despite_cancellation(
                self._record_failure(
                    started=apply.started, error=SCHEMA_CHANGE_STAGED_APPLY_CANCELLED_ERROR, user_id=user_id
                ),
                failure_event="Could not record the cancellation of the apply of a staged schema change",
                schema_change_id=schema_change_id,
            )
            raise
        # The calculation reads the database and runs schema code that raise many types, and each one must end the application.
        except Exception as exc:
            log.exception(
                "The calculation of the impact failed during the apply of a staged schema change",
                schema_change_id=schema_change_id,
            )
            await self._record_failure(started=apply.started, error=error_text(exc), user_id=user_id)
            raise
        if isinstance(update, StagedApplyResult):
            return update

        # A cancelled apply must still end as applied or rolled back, because nothing else rolls back a stopped update.
        return await finish_despite_cancellation(
            self._update_and_announce(apply=apply, update=update, user_id=user_id, context=migrations_run.context),
            failure_event="The apply of a staged schema change failed after it was cancelled",
            schema_change_id=schema_change_id,
            step_id=apply.started.step_id,
        )

    async def _plan_update(
        self, apply: _StartedStagedApply, user_id: str, task_id: str
    ) -> _PlannedUpdate | StagedApplyResult:
        """Replace the impact of the staged schema change and calculate it, then return the update that it plans.

        Returns:
            The update, or how the apply ended when the impact refuses it or could not be calculated; the application
            then holds the same text.

        """
        started = apply.started
        not_calculated = SCHEMA_CHANGE_STAGED_APPLY_NOT_CALCULATED_ERROR
        impact_id = await self.impacts.replace_staged_impact(
            branch=apply.branch.name, schema_change_id=started.schema_change_id, at=apply.at, user_id=user_id
        )
        if impact_id is None:
            return await self._fail(started=started, error=not_calculated, user_id=user_id)
        outcome = await self.calculator.calculate(branch_name=apply.branch.name, impact_id=impact_id, task_id=task_id)
        if not outcome.is_stored:
            return await self._fail(started=started, error=not_calculated, user_id=user_id)

        refusal = build_apply_refusal_text(staged=apply.staged, outcome=outcome)
        if refusal is not None:
            await self.recorder.refuse(started=started, text=refusal, user_id=user_id)
            return _refused(schema_change_id=started.schema_change_id, error=refusal)
        if outcome.error is not None:
            return await self._fail(started=started, error=outcome.error, user_id=user_id)
        step = outcome.step
        if step is None or step.candidate is None or step.origin_schema is None:
            return await self._fail(started=started, error=not_calculated, user_id=user_id)
        return _PlannedUpdate(origin_schema=step.origin_schema, candidate=step.candidate)

    async def _update_and_announce(
        self,
        apply: _StartedStagedApply,
        update: _PlannedUpdate,
        user_id: str,
        context: InfrahubContext,
    ) -> StagedApplyResult:
        schema_change_id = apply.started.schema_change_id
        origin_schema = update.origin_schema
        candidate = update.candidate
        versions: list[int] = []

        async def record_completion() -> None:
            versions.append(
                await self.recorder.complete(
                    started=apply.started, branch=apply.branch, applied_at=apply.at, user_id=user_id
                )
            )

        try:
            await self.update_executor.execute(
                branch=apply.branch,
                origin_schema=origin_schema,
                rollback_schema=origin_schema,
                candidate_schema=candidate.schema,
                at=apply.at,
                context=context,
                diff=candidate.validation.diff,
                migrations=candidate.validation.migrations,
                limit=candidate.validation.diff.all,
                user_id=user_id,
                step_id=apply.started.step_id,
                final_step=record_completion,
            )
        # The update saves a schema and runs migrations that raise many types, and each one must end the application.
        except Exception as exc:
            log.exception(
                "The apply of a staged schema change failed",
                schema_change_id=schema_change_id,
                step_id=apply.started.step_id,
            )
            await self._record_failure(started=apply.started, error=error_text(exc), user_id=user_id)
            raise

        (version,) = versions
        schema_hash = apply.branch.active_schema_hash.main
        applied_event = SchemaChangeAppliedEvent(
            branch_name=apply.branch.name,
            schema_change_id=schema_change_id,
            version=version,
            schema_hash=schema_hash,
            meta=EventMeta.from_context(context=context.to_event_context(), branch=apply.branch),
        )
        # The meta of the child marks the applied event as a parent, so it is built before that event is sent.
        schema_update_meta = EventMeta.from_parent(parent=applied_event)
        await self.event_service.send(event=applied_event)
        await self.after_update.notify(branch=apply.branch, diff=candidate.validation.diff, meta=schema_update_meta)
        return StagedApplyResult(
            status=StagedApplyStatus.APPLIED,
            schema_change_id=schema_change_id,
            version=version,
            schema_hash=schema_hash,
        )

    async def _fail(self, started: StartedApply, error: str, user_id: str) -> StagedApplyResult:
        await self.recorder.fail(started=started, error=error, user_id=user_id)
        return StagedApplyResult(
            status=StagedApplyStatus.FAILED, schema_change_id=started.schema_change_id, error=error
        )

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


def _refused(schema_change_id: str | None, error: str) -> StagedApplyResult:
    return StagedApplyResult(status=StagedApplyStatus.REFUSED, schema_change_id=schema_change_id, error=error)


def _refused_without_staged_change(branch_name: str) -> StagedApplyResult:
    return _refused(schema_change_id=None, error=StagedSchemaChangeNotFoundError(branch_name=branch_name).message)
