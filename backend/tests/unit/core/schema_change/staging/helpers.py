from __future__ import annotations

import asyncio
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from infrahub.core.schema_change.enums import SchemaChangeImpactStatus
from infrahub.core.schema_change.protocols import (
    BranchSchemaStateReader,
    BranchStateReader,
    BranchWriteChecker,
    DataChangeCounter,
    ImpactCalculator,
    ImpactRecordKindReader,
    MigrationCounter,
    SchemaChangeStepPlanner,
    SchemaUpdateAnnouncer,
    StagedApplyRecorder,
    StagedImpactStore,
    StagedOperationFitChecker,
    StagedSchemaChangeReader,
    StepValidator,
)
from infrahub.core.schema_change.staging.data_change_counter import DataChangeCounts

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from infrahub.core.branch import Branch
    from infrahub.core.migrations.shared import MigrationKindCount
    from infrahub.core.models import SchemaDiff, SchemaUpdateMigrationInfo, SchemaUpdateValidationResult
    from infrahub.core.path import SchemaPath
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.enums import SchemaChangeStepDirection
    from infrahub.core.schema_change.models import SchemaChangeImpact, StagedOperationProblem
    from infrahub.core.schema_change.operations import SchemaOperation
    from infrahub.core.schema_change.replay.conflict_resolutions import SchemaConflictResolutions
    from infrahub.core.schema_change.replay.planner import PlannedStep, StoredSchemaChange
    from infrahub.core.schema_change.replay.validation_runner import ValidationOutcome
    from infrahub.core.schema_change.repository import StagedSchemaChangeState, StartedApply
    from infrahub.core.schema_change.staging.branch_schema_reader import BranchSchemaState
    from infrahub.core.schema_change.staging.calculator import StagedImpactOutcome
    from infrahub.core.schema_change.staging.impact_builder import BuiltImpact, ImpactCalculationFacts
    from infrahub.core.schema_change.staging.operation_checker import StagedOperationCheck
    from infrahub.core.timestamp import Timestamp
    from infrahub.events import EventMeta


@dataclass(frozen=True)
class StepValidationCall:
    branch: Branch
    schema: SchemaBranch
    validation: SchemaUpdateValidationResult
    skip: frozenset[SchemaPath]
    is_isolated: bool


class RecordingStepValidator(StepValidator):
    """Returns the outcomes it was built with, or raises the error it was built with, and keeps each call."""

    def __init__(self, *, outcomes: Sequence[ValidationOutcome] = (), error: Exception | None = None) -> None:
        self.outcomes = list(outcomes)
        self.error = error
        self.calls: list[StepValidationCall] = []

    async def run(
        self,
        *,
        branch: Branch,
        schema: SchemaBranch,
        validation: SchemaUpdateValidationResult,
        skip: frozenset[SchemaPath],
        is_isolated: bool,
    ) -> list[ValidationOutcome]:
        self.calls.append(
            StepValidationCall(branch=branch, schema=schema, validation=validation, skip=skip, is_isolated=is_isolated)
        )
        if self.error is not None:
            raise self.error
        return list(self.outcomes)


@dataclass(frozen=True)
class MigrationCountCall:
    branch: Branch
    previous_schema: SchemaBranch
    new_schema: SchemaBranch
    migrations: list[SchemaUpdateMigrationInfo]
    at: Timestamp


class RecordingMigrationCounter(MigrationCounter):
    """Returns the counts it was built with for each migration, by migration name, and keeps each call.

    A migration whose name it does not hold changes no node. With an error, it raises it instead. When it leaves the
    counts out, it returns none for any migration.
    """

    def __init__(
        self,
        *,
        kind_counts: Mapping[str, tuple[MigrationKindCount, ...]] | None = None,
        error: Exception | None = None,
        leaves_counts_out: bool = False,
    ) -> None:
        self.kind_counts = dict(kind_counts or {})
        self.error = error
        self.leaves_counts_out = leaves_counts_out
        self.calls: list[MigrationCountCall] = []

    async def count(
        self,
        *,
        branch: Branch,
        previous_schema: SchemaBranch,
        new_schema: SchemaBranch,
        migrations: Sequence[SchemaUpdateMigrationInfo],
        at: Timestamp,
    ) -> list[tuple[MigrationKindCount, ...]]:
        self.calls.append(
            MigrationCountCall(
                branch=branch,
                previous_schema=previous_schema,
                new_schema=new_schema,
                migrations=list(migrations),
                at=at,
            )
        )
        if self.error is not None:
            raise self.error
        if self.leaves_counts_out:
            return []
        return [self.kind_counts.get(migration.migration_name, ()) for migration in migrations]


@dataclass(frozen=True)
class ImpactCompletion:
    impact_id: str
    built: BuiltImpact | None
    facts: ImpactCalculationFacts
    invalid_operations: tuple[StagedOperationProblem, ...]
    schema_error: str | None


@dataclass(frozen=True)
class ImpactFailure:
    impact_id: str
    error: str


STORE_TASK_ID = "store_task_id"
REPLACE_IMPACT = "replace_impact"
READ_BRANCH = "read_branch"
READ_SCHEMA = "read_schema"


@dataclass(frozen=True)
class ImpactStoreErrors:
    """The error that each call of an impact store raises; none for a call that raises nothing."""

    replacement: Exception | None = None
    read: Exception | None = None
    task: Exception | None = None
    completion: Exception | None = None
    failure: Exception | None = None


class RecordingImpactStore(StagedImpactStore):
    """Holds one impact, or none, and keeps what a calculation writes to it.

    A write to an impact that it does not hold, or that is not running, writes nothing. With an error for a
    replacement, a read, a task, a completion or a failure, that call raises it instead.
    """

    def __init__(
        self,
        *,
        impact: SchemaChangeImpact | None,
        journal: list[str],
        errors: ImpactStoreErrors | None = None,
    ) -> None:
        self.impact = impact
        self.journal = journal
        self.errors = ImpactStoreErrors() if errors is None else errors
        self.task_ids: list[str] = []
        self.completions: list[ImpactCompletion] = []
        self.failures: list[ImpactFailure] = []

    def _is_running(self, impact_id: str) -> bool:
        return (
            self.impact is not None
            and self.impact.uuid == impact_id
            and self.impact.status is SchemaChangeImpactStatus.RUNNING
            and not self.completions
            and not self.failures
        )

    async def replace_staged_impact(
        self, *, branch: str, schema_change_id: str, at: Timestamp, user_id: str
    ) -> str | None:
        """Return the ID of the impact it holds, as the running impact that replaces the one of the branch."""
        if self.errors.replacement is not None:
            raise self.errors.replacement
        if self.impact is None:
            return None
        self.journal.append(REPLACE_IMPACT)
        return self.impact.uuid

    async def get_impact(self, *, impact_id: str) -> SchemaChangeImpact | None:
        if self.errors.read is not None:
            raise self.errors.read
        if self.impact is None or self.impact.uuid != impact_id:
            return None
        return self.impact

    async def set_impact_task_id(self, *, impact_id: str, task_id: str) -> bool:
        if self.errors.task is not None:
            raise self.errors.task
        if not self._is_running(impact_id=impact_id):
            return False
        self.journal.append(STORE_TASK_ID)
        self.task_ids.append(task_id)
        return True

    async def get_schema_change_impacts(self, *, schema_change_ids: Sequence[str]) -> dict[str, SchemaChangeImpact]:
        raise NotImplementedError

    async def complete_impact(
        self,
        *,
        impact_id: str,
        built: BuiltImpact | None,
        facts: ImpactCalculationFacts,
        invalid_operations: Sequence[StagedOperationProblem],
        schema_error: str | None,
    ) -> bool:
        if self.errors.completion is not None:
            raise self.errors.completion
        if not self._is_running(impact_id=impact_id):
            return False
        self.completions.append(
            ImpactCompletion(
                impact_id=impact_id,
                built=built,
                facts=facts,
                invalid_operations=tuple(invalid_operations),
                schema_error=schema_error,
            )
        )
        return True

    async def fail_impact(self, *, impact_id: str, error: str) -> bool:
        if self.errors.failure is not None:
            raise self.errors.failure
        if not self._is_running(impact_id=impact_id):
            return False
        self.failures.append(ImpactFailure(impact_id=impact_id, error=error))
        return True


class FixedStagedSchemaChangeReader(StagedSchemaChangeReader):
    """Returns the staged schema change it was built with for each branch, or none for a branch it does not hold.

    With an error, it raises it instead.
    """

    def __init__(self, *, staged: Mapping[str, StagedSchemaChangeState], error: Exception | None = None) -> None:
        self.staged = dict(staged)
        self.error = error

    async def get_staged_schema_change(self, *, branch: str) -> StagedSchemaChangeState | None:
        if self.error is not None:
            raise self.error
        return self.staged.get(branch)


class FixedImpactRecordKindReader(ImpactRecordKindReader):
    """Returns the kinds it was built with for each impact, and no key for an impact it does not hold."""

    def __init__(self, *, kinds: Mapping[str, tuple[str, ...]]) -> None:
        self.kinds = dict(kinds)

    async def list_impact_record_kinds(self, *, impact_ids: Sequence[str]) -> dict[str, tuple[str, ...]]:
        return {impact_id: self.kinds[impact_id] for impact_id in impact_ids if impact_id in self.kinds}


@dataclass(frozen=True)
class DataChangeCountCall:
    branch: str
    kinds: tuple[str, ...]
    since: Timestamp


class RecordingDataChangeCounter(DataChangeCounter):
    """Returns the count it was built with for each kind asked for, zero for another kind, and keeps each call."""

    def __init__(self, *, counts: Mapping[str, int], limit_reached: bool = False) -> None:
        self.counts = dict(counts)
        self.limit_reached = limit_reached
        self.calls: list[DataChangeCountCall] = []

    async def count(self, *, branch: str, kinds: Sequence[str], since: Timestamp) -> DataChangeCounts:
        self.calls.append(DataChangeCountCall(branch=branch, kinds=tuple(kinds), since=since))
        return DataChangeCounts(
            counts={kind: self.counts.get(kind, 0) for kind in kinds}, limit_reached=self.limit_reached
        )


class FixedBranchReader(BranchStateReader):
    """Returns the branches it was built with, by name, or raises the error it was built with."""

    def __init__(self, *, branches: Sequence[Branch], journal: list[str], error: Exception | None = None) -> None:
        self.branches = {branch.name: branch for branch in branches}
        self.journal = journal
        self.error = error

    async def get_branch(self, *, name: str) -> Branch:
        self.journal.append(READ_BRANCH)
        if self.error is not None:
            raise self.error
        return self.branches[name]


class FixedBranchSchemaReader(BranchSchemaStateReader):
    """Returns the schema and the hash it was built with for each branch, by name."""

    def __init__(self, *, states: Mapping[str, BranchSchemaState], journal: list[str]) -> None:
        self.states = dict(states)
        self.journal = journal

    async def read(self, *, branch: Branch) -> BranchSchemaState:
        self.journal.append(READ_SCHEMA)
        return self.states[branch.name]


class RaisingOperationChecker(StagedOperationFitChecker):
    """Raises the error it was built with for every check."""

    def __init__(self, *, error: Exception) -> None:
        self.error = error

    def check(
        self,
        *,
        branch_schema: SchemaBranch,
        default_branch_schema: SchemaBranch,
        operations: Sequence[SchemaOperation],
    ) -> StagedOperationCheck:
        raise self.error


class RaisingStepPlanner(SchemaChangeStepPlanner):
    """Raises the error it was built with for every plan."""

    def __init__(self, *, error: Exception) -> None:
        self.error = error

    def plan_direction(  # noqa: PLR0913  the signature of the protocol
        self,
        *,
        direction: SchemaChangeStepDirection,
        saves_schema: bool,
        base_schema: SchemaBranch,
        target_schema: SchemaBranch,
        target_changes: Sequence[StoredSchemaChange],
        changes: Sequence[StoredSchemaChange],
        resolutions: SchemaConflictResolutions,
    ) -> tuple[PlannedStep, ...]:
        raise self.error


class CandidateDroppingStepPlanner(SchemaChangeStepPlanner):
    """Returns the steps of the planner it was built with, each without its candidate."""

    def __init__(self, *, planner: SchemaChangeStepPlanner) -> None:
        self.planner = planner

    def plan_direction(  # noqa: PLR0913  the signature of the protocol
        self,
        *,
        direction: SchemaChangeStepDirection,
        saves_schema: bool,
        base_schema: SchemaBranch,
        target_schema: SchemaBranch,
        target_changes: Sequence[StoredSchemaChange],
        changes: Sequence[StoredSchemaChange],
        resolutions: SchemaConflictResolutions,
    ) -> tuple[PlannedStep, ...]:
        steps = self.planner.plan_direction(
            direction=direction,
            saves_schema=saves_schema,
            base_schema=base_schema,
            target_schema=target_schema,
            target_changes=target_changes,
            changes=changes,
            resolutions=resolutions,
        )
        return tuple(replace(step, candidate=None, origin_schema=None, checked=False) for step in steps)


CALCULATE_IMPACT = "calculate_impact"
CHECK_BRANCH_STATUS = "check_branch_status"
APPLY_START = "apply_start"
APPLY_REFUSE = "apply_refuse"
APPLY_COMPLETE = "apply_complete"
APPLY_FAIL = "apply_fail"
NOTIFY_SCHEMA_UPDATE = "notify_schema_update"


class FixedBranchWriteChecker(BranchWriteChecker):
    """Accepts every branch, or raises the error it was built with."""

    def __init__(self, *, journal: list[str], error: Exception | None = None) -> None:
        self.journal = journal
        self.error = error

    async def check(self, branch: Branch) -> None:
        self.journal.append(CHECK_BRANCH_STATUS)
        if self.error is not None:
            raise self.error


@dataclass(frozen=True)
class ImpactCalculationCall:
    branch_name: str
    impact_id: str
    task_id: str


class FixedImpactCalculator(ImpactCalculator):
    """Returns the outcome it was built with, or raises the error it was built with, and keeps each call.

    With a gate, it sets `started` and waits for `released` before it returns.
    """

    def __init__(
        self,
        *,
        outcome: StagedImpactOutcome,
        journal: list[str],
        error: Exception | None = None,
        is_gated: bool = False,
    ) -> None:
        self.outcome = outcome
        self.journal = journal
        self.error = error
        self.is_gated = is_gated
        self.started = asyncio.Event()
        self.released = asyncio.Event()
        self.calls: list[ImpactCalculationCall] = []

    async def calculate(self, *, branch_name: str, impact_id: str, task_id: str) -> StagedImpactOutcome:
        self.journal.append(CALCULATE_IMPACT)
        self.calls.append(ImpactCalculationCall(branch_name=branch_name, impact_id=impact_id, task_id=task_id))
        if self.is_gated:
            self.started.set()
            await self.released.wait()
        if self.error is not None:
            raise self.error
        return self.outcome


@dataclass(frozen=True)
class ApplyRecorderCall:
    method: str
    arguments: dict[str, object]


@dataclass(frozen=True)
class ApplyRecorderErrors:
    """The error that each call of an apply recorder raises; none for a call that raises nothing."""

    completion: Exception | None = None
    failure: Exception | None = None


class RecordingStagedApplyRecorder(StagedApplyRecorder):
    """Keeps each call, and returns the started apply and the version it was built with.

    Without a started apply, `start` returns none. With an error for a completion or a failure, that call raises it
    after it is kept.
    """

    def __init__(
        self,
        *,
        started: StartedApply | None,
        version: int,
        journal: list[str],
        errors: ApplyRecorderErrors | None = None,
    ) -> None:
        self.started = started
        self.version = version
        self.journal = journal
        self.errors = ApplyRecorderErrors() if errors is None else errors
        self.calls: list[ApplyRecorderCall] = []

    def _keep(self, method: str, **arguments: object) -> None:
        self.journal.append(method)
        self.calls.append(ApplyRecorderCall(method=method, arguments=arguments))

    async def start(
        self,
        *,
        schema_change_id: str,
        branch: str,
        at: Timestamp,
        branch_schema_changed_at: Timestamp | None,
        user_id: str,
    ) -> StartedApply | None:
        self._keep(
            APPLY_START,
            schema_change_id=schema_change_id,
            branch=branch,
            at=at,
            branch_schema_changed_at=branch_schema_changed_at,
            user_id=user_id,
        )
        return self.started

    async def refuse(self, *, started: StartedApply, text: str, user_id: str) -> bool:
        self._keep(APPLY_REFUSE, started=started, text=text, user_id=user_id)
        return True

    async def complete(self, *, started: StartedApply, branch: Branch, applied_at: Timestamp, user_id: str) -> int:
        self._keep(APPLY_COMPLETE, started=started, branch=branch, applied_at=applied_at, user_id=user_id)
        if self.errors.completion is not None:
            raise self.errors.completion
        return self.version

    async def fail(self, *, started: StartedApply, error: str, user_id: str) -> bool:
        self._keep(APPLY_FAIL, started=started, error=error, user_id=user_id)
        if self.errors.failure is not None:
            raise self.errors.failure
        return True


@dataclass(frozen=True)
class SchemaUpdateNotification:
    branch: Branch
    diff: SchemaDiff
    meta: EventMeta


class RecordingSchemaUpdateAnnouncer(SchemaUpdateAnnouncer):
    """Keeps each schema update it is told of."""

    def __init__(self, *, journal: list[str]) -> None:
        self.journal = journal
        self.notifications: list[SchemaUpdateNotification] = []

    async def notify(self, *, branch: Branch, diff: SchemaDiff, meta: EventMeta) -> None:
        self.journal.append(NOTIFY_SCHEMA_UPDATE)
        self.notifications.append(SchemaUpdateNotification(branch=branch, diff=diff, meta=meta))
