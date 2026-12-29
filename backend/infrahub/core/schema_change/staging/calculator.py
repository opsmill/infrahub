from __future__ import annotations

import asyncio
from contextlib import contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING

from infrahub.core.schema_change.constants import (
    SCHEMA_CHANGE_IMPACT_STAGE_MIGRATION_COUNT,
    SCHEMA_CHANGE_IMPACT_STAGE_OPERATION_CHECK,
    SCHEMA_CHANGE_IMPACT_STAGE_PLANNING,
    SCHEMA_CHANGE_IMPACT_STAGE_READ,
    SCHEMA_CHANGE_IMPACT_STAGE_STORE,
    SCHEMA_CHANGE_IMPACT_STAGE_VALIDATION,
    SCHEMA_CHANGE_STAGED_IMPACT_LOCK_ERROR,
    SCHEMA_CHANGE_STAGED_IMPACT_LOCK_NAMESPACE,
    SCHEMA_CHANGE_STAGED_IMPACT_MIGRATION_COUNT_ERROR,
    SCHEMA_CHANGE_STAGED_IMPACT_OPERATION_CHECK_ERROR,
    SCHEMA_CHANGE_STAGED_IMPACT_PLANNING_ERROR,
    SCHEMA_CHANGE_STAGED_IMPACT_READ_ERROR,
    SCHEMA_CHANGE_STAGED_IMPACT_STORE_ERROR,
    SCHEMA_CHANGE_STAGED_IMPACT_VALIDATION_ERROR,
)
from infrahub.core.schema_change.enums import SchemaChangeImpactStatus, SchemaChangeStepDirection
from infrahub.core.schema_change.impact.impact_builder import (
    BuiltImpact,
    BuiltImpactStep,
    ImpactCalculationFacts,
)
from infrahub.core.schema_change.replay.conflict_resolutions import SchemaConflictResolutions
from infrahub.core.schema_change.replay.planner import StoredSchemaChange
from infrahub.core.timestamp import Timestamp
from infrahub.log import get_run_logger

if TYPE_CHECKING:
    from collections.abc import Coroutine, Generator
    from typing import Any

    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.impact.impact_builder import PlannedStepMigrationCounter, PlannedStepValidator
    from infrahub.core.schema_change.models import StagedOperationProblem
    from infrahub.core.schema_change.protocols import (
        BranchSchemaStateReader,
        SchemaChangeStepPlanner,
        StagedImpactStore,
        StagedOperationFitChecker,
        StagedSchemaChangeReader,
    )
    from infrahub.core.schema_change.replay.planner import PlannedStep
    from infrahub.core.schema_change.replay.validation_runner import ValidationOutcome
    from infrahub.core.schema_change.repository import StagedSchemaChangeState
    from infrahub.core.schema_change.staging.operation_checker import StagedOperationCheck
    from infrahub.lock import InfrahubLock, InfrahubLockRegistry

STAGED_SCHEMA_CHANGE_PLANNING_VERSION = 0
"""The version under which a staged schema change is planned; it gets its own version when it is applied."""


@dataclass(frozen=True)
class StagedImpactOutcome:
    """What a calculation found and whether the impact holds it, so that a caller need not read the impact back."""

    is_stored: bool
    """Whether the calculation wrote the impact; False when the impact or its staged schema change was no longer stored."""

    invalid_operations: tuple[StagedOperationProblem, ...] = ()
    """One entry for each operation that no longer fits the schema of the branch."""

    schema_error: str | None = None
    """Why the schema that the operations produce is not valid; set only when every operation fits."""

    validations: tuple[ValidationOutcome, ...] = ()
    """The outcome of each constraint of the planned step; empty when the step was not validated."""

    step: PlannedStep | None = None
    """The planned step of the staged schema change; none when no step was planned."""

    error: str | None = None
    """Why the calculation failed; the impact holds the same text."""

    def __post_init__(self) -> None:
        """Refuse the fields of an invalid schema change, of a failed calculation and of a calculated impact together.

        Raises:
            ValueError: When the outcome holds both invalid operations and a schema error, holds either of them with
                validations, a step or an error, or holds both validations and an error.

        """
        if self.invalid_operations and self.schema_error is not None:
            raise ValueError("The outcome of a calculation holds both invalid operations and a schema error")
        is_invalid = bool(self.invalid_operations) or self.schema_error is not None
        if is_invalid and (self.validations or self.step is not None or self.error is not None):
            raise ValueError(
                "The outcome of a calculation holds invalid operations or a schema error together with validations, "
                "a step or an error"
            )
        if self.error is not None and self.validations:
            raise ValueError("The outcome of a calculation holds both an error and validations")


class ImpactStageError(Exception):
    """One stage of a calculation raised; the error it raised is the cause."""

    def __init__(self, error: str) -> None:
        super().__init__(error)
        self.error = error


@contextmanager
def _stage(error: str) -> Generator[None]:
    """Name the stage that the block runs, for the error that an impact stores.

    Raises:
        ImpactStageError: When the block raises an exception, which is its cause; it holds `error`.

    """
    try:
        yield
    # A stage reads the database or runs schema code that raises many types, so no narrower type covers what it raises.
    except Exception as exc:
        raise ImpactStageError(error) from exc


@dataclass(frozen=True)
class _BranchReading:
    branch: Branch
    schema: SchemaBranch
    default_branch_schema: SchemaBranch
    facts: ImpactCalculationFacts


class StagedImpactCalculator:
    """Calculates the impact of the schema change staged on a branch and stores it; one calculation runs on a branch at a time."""

    def __init__(
        self,
        *,
        impacts: StagedImpactStore,
        schema_changes: StagedSchemaChangeReader,
        schema_reader: BranchSchemaStateReader,
        operation_checker: StagedOperationFitChecker,
        planner: SchemaChangeStepPlanner,
        step_validator: PlannedStepValidator,
        migration_counter: PlannedStepMigrationCounter,
        lock_registry: InfrahubLockRegistry,
        lock_ttl_seconds: int,
        impact_check_interval_seconds: float,
        default_branch_name: str,
    ) -> None:
        self.impacts = impacts
        self.schema_changes = schema_changes
        self.schema_reader = schema_reader
        self.operation_checker = operation_checker
        self.planner = planner
        self.step_validator = step_validator
        self.migration_counter = migration_counter
        self.lock_registry = lock_registry
        self.lock_ttl_seconds = lock_ttl_seconds
        self.impact_check_interval_seconds = impact_check_interval_seconds
        self.default_branch_name = default_branch_name

    async def calculate(self, *, branch_name: str, impact_id: str, task_id: str) -> StagedImpactOutcome:
        """Calculate the running impact `impact_id` of the schema change staged on a branch, and store the result.

        Nothing is stored when the impact is no longer running, or it or its staged schema change is no longer stored.
        A stage that raises, taking the lock of the branch included, sets the impact to failed with a fixed text that
        names the stage, and the exception is logged. The schema and the data of the branch are not changed.

        Args:
            task_id: The ID of the task that runs the calculation, which the impact stores before the branch is read.

        Raises:
            Exception: When the impact cannot be set to failed after a stage raised; the impact then stays running.

        """
        try:
            lock = await self._take_lock(branch_name=branch_name)
        except ImpactStageError as exc:
            return await self._fail(branch_name=branch_name, impact_id=impact_id, stage_error=exc)
        try:
            return await self._calculate(branch_name=branch_name, impact_id=impact_id, task_id=task_id)
        except ImpactStageError as exc:
            return await self._fail(branch_name=branch_name, impact_id=impact_id, stage_error=exc)
        finally:
            await lock.release()

    async def _take_lock(self, branch_name: str) -> InfrahubLock:
        with _stage(error=SCHEMA_CHANGE_STAGED_IMPACT_LOCK_ERROR):
            lock = self.lock_registry.get(
                name=branch_name,
                namespace=SCHEMA_CHANGE_STAGED_IMPACT_LOCK_NAMESPACE,
                ttl=self.lock_ttl_seconds,
                renew=True,
            )
            await lock.acquire()
        return lock

    async def _fail(self, branch_name: str, impact_id: str, stage_error: ImpactStageError) -> StagedImpactOutcome:
        """Log the exception of a stage that raised and set the impact to failed with the text of the stage.

        Raises:
            Exception: The error that setting the impact to failed raised.

        """
        get_run_logger().exception(
            "The calculation of the impact %s of the schema change staged on the branch %s failed",
            impact_id,
            branch_name,
            exc_info=stage_error,
        )
        is_stored = await self.impacts.fail_impact(impact_id=impact_id, error=stage_error.error)
        return StagedImpactOutcome(is_stored=is_stored, error=stage_error.error)

    async def _calculate(self, branch_name: str, impact_id: str, task_id: str) -> StagedImpactOutcome:
        with _stage(error=SCHEMA_CHANGE_STAGED_IMPACT_READ_ERROR):
            staged = await self._read_staged(branch_name=branch_name, impact_id=impact_id, task_id=task_id)
            if staged is None:
                return StagedImpactOutcome(is_stored=False)
            await self.impacts.set_impact_stage(impact_id=impact_id, stage=SCHEMA_CHANGE_IMPACT_STAGE_READ)
            reading = await self._read_branch(branch_name=branch_name)

        with _stage(error=SCHEMA_CHANGE_STAGED_IMPACT_OPERATION_CHECK_ERROR):
            await self.impacts.set_impact_stage(impact_id=impact_id, stage=SCHEMA_CHANGE_IMPACT_STAGE_OPERATION_CHECK)
            check = self.operation_checker.check(
                branch_schema=reading.schema,
                default_branch_schema=reading.default_branch_schema,
                operations=staged.operations,
            )
        if check.problems or check.schema_error is not None:
            is_stored = await self._complete(impact_id=impact_id, built=None, facts=reading.facts, check=check)
            return StagedImpactOutcome(
                is_stored=is_stored, invalid_operations=check.problems, schema_error=check.schema_error
            )

        with _stage(error=SCHEMA_CHANGE_STAGED_IMPACT_PLANNING_ERROR):
            await self.impacts.set_impact_stage(impact_id=impact_id, stage=SCHEMA_CHANGE_IMPACT_STAGE_PLANNING)
            step = self._plan(reading=reading, staged=staged)
        if step.refusal is not None:
            with _stage(error=SCHEMA_CHANGE_STAGED_IMPACT_STORE_ERROR):
                await self.impacts.set_impact_stage(impact_id=impact_id, stage=SCHEMA_CHANGE_IMPACT_STAGE_STORE)
                is_stored = await self.impacts.fail_impact(impact_id=impact_id, error=step.refusal)
            return StagedImpactOutcome(is_stored=is_stored, step=step, error=step.refusal)

        built_step = await self._build_while_running(impact_id=impact_id, step=step, reading=reading)
        if built_step is None:
            return StagedImpactOutcome(is_stored=False)

        is_stored = await self._complete(
            impact_id=impact_id, built=BuiltImpact(steps=(built_step,)), facts=reading.facts, check=check
        )
        return StagedImpactOutcome(is_stored=is_stored, validations=built_step.validations, step=step)

    async def _build_while_running(
        self, impact_id: str, step: PlannedStep, reading: _BranchReading
    ) -> BuiltImpactStep | None:
        # Stage writes and the periodic reads share one database session, so only the work runs concurrently.
        with _stage(error=SCHEMA_CHANGE_STAGED_IMPACT_VALIDATION_ERROR):
            await self.impacts.set_impact_stage(impact_id=impact_id, stage=SCHEMA_CHANGE_IMPACT_STAGE_VALIDATION)
            results = await self._while_running(
                impact_id=impact_id,
                work=self.step_validator.validate(steps=[step], branch=reading.branch, is_isolated=True),
            )
            if results is None:
                return None
            (validation,) = results
        with _stage(error=SCHEMA_CHANGE_STAGED_IMPACT_MIGRATION_COUNT_ERROR):
            await self.impacts.set_impact_stage(impact_id=impact_id, stage=SCHEMA_CHANGE_IMPACT_STAGE_MIGRATION_COUNT)
            counts = await self._while_running(
                impact_id=impact_id,
                work=self.migration_counter.count(
                    steps=[step], branch=reading.branch, at=reading.facts.calculated_at, scopes=None
                ),
            )
            if counts is None:
                return None
            (migrations,) = counts
        return BuiltImpactStep(
            step=step, status=validation.status, migrations=migrations, validations=validation.validations
        )

    async def _while_running[T](self, *, impact_id: str, work: Coroutine[Any, Any, T]) -> T | None:
        """Cancel long-running work if a staging, recalculation or discard replaces its impact."""
        build = asyncio.create_task(work)
        try:
            while True:
                done, _ = await asyncio.wait({build}, timeout=self.impact_check_interval_seconds)
                if done:
                    return build.result()
                if not await self._is_impact_running(impact_id=impact_id):
                    build.cancel()
                    await asyncio.wait({build})
                    return None
        finally:
            build.cancel()

    async def _is_impact_running(self, impact_id: str) -> bool:
        """Return whether the impact is still running; a read that fails counts as running."""
        try:
            impact = await self.impacts.get_impact(impact_id=impact_id)
        # The read only saves the time of a build whose result is discarded, so no error of it may stop the build.
        except Exception:  # noqa: BLE001
            get_run_logger().warning(
                "The impact %s could not be read while its calculation runs", impact_id, exc_info=True
            )
            return True
        return impact is not None and impact.status is SchemaChangeImpactStatus.RUNNING

    async def _read_staged(self, branch_name: str, impact_id: str, task_id: str) -> StagedSchemaChangeState | None:
        """Return the staged schema change of a running impact that now holds the task, or none when either is gone."""
        staged = await self.schema_changes.get_staged_schema_change(branch=branch_name)
        if staged is None:
            return None
        if not await self.impacts.set_impact_task_id(impact_id=impact_id, task_id=task_id):
            return None
        return staged

    async def _read_branch(self, branch_name: str) -> _BranchReading:
        calculated_at = Timestamp()
        state = await self.schema_reader.read(branch_name=branch_name)
        default_branch_state = state
        if branch_name != self.default_branch_name:
            default_branch_state = await self.schema_reader.read(branch_name=self.default_branch_name)
        return _BranchReading(
            branch=state.branch,
            schema=state.schema,
            default_branch_schema=default_branch_state.schema,
            facts=ImpactCalculationFacts(
                calculated_at=calculated_at,
                branched_from=Timestamp(state.branch.get_branched_from()),
                schema_hash=state.schema_hash,
            ),
        )

    def _plan(self, reading: _BranchReading, staged: StagedSchemaChangeState) -> PlannedStep:
        (step,) = self.planner.plan_direction(
            direction=SchemaChangeStepDirection.DIRECT,
            saves_schema=True,
            base_schema=reading.schema,
            target_schema=reading.schema,
            target_changes=[],
            changes=[
                StoredSchemaChange(
                    schema_change_id=staged.schema_change.uuid,
                    version=STAGED_SCHEMA_CHANGE_PLANNING_VERSION,
                    applied_at=reading.facts.calculated_at,
                    summary=staged.schema_change.summary,
                    source=staged.schema_change.source,
                    operations=staged.operations,
                )
            ],
            resolutions=SchemaConflictResolutions(),
        )
        if step.refusal is None and step.candidate is None:
            raise ValueError(f"The step planned for the schema change {staged.schema_change.uuid} has no candidate")
        return step

    async def _complete(
        self, impact_id: str, built: BuiltImpact | None, facts: ImpactCalculationFacts, check: StagedOperationCheck
    ) -> bool:
        with _stage(error=SCHEMA_CHANGE_STAGED_IMPACT_STORE_ERROR):
            await self.impacts.set_impact_stage(impact_id=impact_id, stage=SCHEMA_CHANGE_IMPACT_STAGE_STORE)
            return await self.impacts.complete_impact(
                impact_id=impact_id,
                built=built,
                facts=facts,
                invalid_operations=check.problems,
                schema_error=check.schema_error,
            )
