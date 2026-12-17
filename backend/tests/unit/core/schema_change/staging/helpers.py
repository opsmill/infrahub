from __future__ import annotations

import asyncio
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from infrahub.core.schema_change.enums import SchemaChangeImpactStatus, SchemaChangeSource, SchemaChangeStatus
from infrahub.core.schema_change.models import SchemaChange
from infrahub.core.schema_change.protocols import (
    BranchSchemaStateReader,
    BranchStateReader,
    DataChangeChecker,
    ImpactRecordKindReader,
    MigrationCounter,
    SchemaChangeStepPlanner,
    StagedImpactStore,
    StagedOperationFitChecker,
    StagedSchemaChangeReader,
    StagedSchemaChangeWriter,
    StagingCandidateReader,
    StepValidator,
)
from infrahub.core.schema_change.repository import StagedSchemaChangeState
from infrahub.lock import InfrahubLock, InfrahubLockRegistry
from tests.adapters.event import MemoryInfrahubEvent
from tests.adapters.workflow import ContextRecordingWorkflow

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Mapping, Sequence
    from typing import Any

    from infrahub.context import InfrahubContext
    from infrahub.core.branch import Branch
    from infrahub.core.migrations.query.selection import MigrationKindCount
    from infrahub.core.models import SchemaUpdateMigrationInfo, SchemaUpdateValidationResult
    from infrahub.core.path import SchemaPath
    from infrahub.core.schema import SchemaRoot
    from infrahub.core.schema.cleared_fields import SchemaFieldClears
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.enums import SchemaChangeStepDirection
    from infrahub.core.schema_change.models import SchemaChangeImpact, StagedOperationProblem
    from infrahub.core.schema_change.operations import SchemaOperation
    from infrahub.core.schema_change.replay.conflict_resolutions import SchemaConflictResolutions
    from infrahub.core.schema_change.replay.planner import PlannedStep, StoredSchemaChange
    from infrahub.core.schema_change.replay.validation_runner import ValidationOutcome
    from infrahub.core.schema_change.repository import (
        StagedSchemaChange,
    )
    from infrahub.core.schema_change.staging.branch_schema_reader import BranchSchemaState
    from infrahub.core.schema_change.staging.impact_builder import BuiltImpact, ImpactCalculationFacts
    from infrahub.core.schema_change.staging.operation_checker import StagedOperationCheck
    from infrahub.core.schema_change.staging.stager import StagingCandidate
    from infrahub.core.timestamp import Timestamp
    from infrahub.events import InfrahubEvent
    from infrahub.events.models import EventContext
    from infrahub.workflows.constants import WorkflowPriority
    from infrahub.workflows.models import WorkflowDefinition, WorkflowInfo
    from tests.adapters.lock import LockTimeline

HELD_CALL_WAIT_SECONDS = 30
"""How long a test waits for a held double to receive its call before the test fails."""

BRANCH_NAME = "device-serials"
SCHEMA_CHANGE_ID = "18a2cd60-2222-4a6b-9c3d-2e4f6a8b0c1d"
STAGED_AT = "2026-03-02T09:00:00.000000Z"
USER_ID = "a1b2c3d4-0000-4000-8000-000000000001"
DEFAULT_BRANCH_NAME = "main"
LOCK_TTL_SECONDS = 60
IMPACT_CHECK_INTERVAL_SECONDS = 0.01


def build_staged(
    *,
    operations: Sequence[SchemaOperation] = (),
    running_apply_started_at: Timestamp | None = None,
    schema_change_id: str = SCHEMA_CHANGE_ID,
) -> StagedSchemaChangeState:
    """Return the schema change staged on `BRANCH_NAME` by `USER_ID` at `STAGED_AT`, with these operations."""
    return StagedSchemaChangeState(
        schema_change=SchemaChange(
            uuid=schema_change_id,
            branch=BRANCH_NAME,
            status=SchemaChangeStatus.STAGED,
            source=SchemaChangeSource.USER,
            summary="Add the serial of a device",
            format_version=1,
            created_at=STAGED_AT,
            created_by=USER_ID,
            updated_at=STAGED_AT,
            updated_by=USER_ID,
        ),
        operations=tuple(operations),
        running_apply_started_at=running_apply_started_at,
    )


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


RECALCULATION_REPLACEMENT = "recalculation"
APPLY_REPLACEMENT = "apply"


@dataclass(frozen=True)
class ImpactReplacement:
    branch: str
    schema_change_id: str
    at: Timestamp
    user_id: str
    purpose: str
    """`RECALCULATION_REPLACEMENT` or `APPLY_REPLACEMENT`, after the method called."""


STORE_TASK_ID = "store_task_id"
REPLACE_IMPACT = "replace_impact"
READ_BRANCH = "read_branch"
READ_SCHEMA = "read_schema"


@dataclass(frozen=True)
class ImpactStoreErrors:
    """The error that each call of an impact store raises; none for a call that raises nothing."""

    replacement: Exception | None = None
    task: Exception | None = None
    completion: Exception | None = None
    failure: Exception | None = None
    read: Exception | None = None


class RecordingImpactStore(StagedImpactStore):
    """Holds one impact, or none, and keeps what a calculation writes to it.

    A write to an impact that it does not hold, or that is not running, writes nothing. With an error for a
    replacement, a task, a completion, a failure or a read, that call raises it instead.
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
        self.replacements: list[ImpactReplacement] = []
        self.task_ids: list[str] = []
        self.completions: list[ImpactCompletion] = []
        self.failures: list[ImpactFailure] = []
        self.reads = 0

    def _is_running(self, impact_id: str) -> bool:
        return (
            self.impact is not None
            and self.impact.uuid == impact_id
            and self.impact.status is SchemaChangeImpactStatus.RUNNING
            and not self.completions
            and not self.failures
        )

    async def replace_staged_impact_for_recalculation(
        self, *, branch: str, schema_change_id: str, at: Timestamp, user_id: str
    ) -> str | None:
        return await self._replace(
            replacement=ImpactReplacement(
                branch=branch,
                schema_change_id=schema_change_id,
                at=at,
                user_id=user_id,
                purpose=RECALCULATION_REPLACEMENT,
            )
        )

    async def replace_staged_impact_for_apply(
        self, *, branch: str, schema_change_id: str, at: Timestamp, user_id: str
    ) -> str | None:
        return await self._replace(
            replacement=ImpactReplacement(
                branch=branch, schema_change_id=schema_change_id, at=at, user_id=user_id, purpose=APPLY_REPLACEMENT
            )
        )

    async def _replace(self, replacement: ImpactReplacement) -> str | None:
        """Return the ID of the impact it holds, as the running impact that replaces the one of the branch."""
        if self.errors.replacement is not None:
            raise self.errors.replacement
        if self.impact is None:
            return None
        self.journal.append(REPLACE_IMPACT)
        self.replacements.append(replacement)
        return self.impact.uuid

    async def get_impact(self, *, impact_id: str) -> SchemaChangeImpact | None:
        self.reads += 1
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


class HeldImpactReplacingStore(RecordingImpactStore):
    """Holds each replacement of the staged impact until a test sets `release`, then replaces as its parent does.

    `waiting` is set once a replacement waits.
    """

    def __init__(self, *, impact: SchemaChangeImpact, journal: list[str]) -> None:
        super().__init__(impact=impact, journal=journal)
        self.waiting = asyncio.Event()
        self.release = asyncio.Event()

    async def _replace(self, replacement: ImpactReplacement) -> str | None:
        self.waiting.set()
        await self.release.wait()
        return await super()._replace(replacement=replacement)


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


class PausingStagedSchemaChangeReader(StagedSchemaChangeReader):
    """Awaits the pause it was built with before it answers that the branch has no staged schema change."""

    def __init__(self, *, pause: Callable[[], Awaitable[None]]) -> None:
        self.pause = pause

    async def get_staged_schema_change(self, *, branch: str) -> StagedSchemaChangeState | None:
        await self.pause()
        return None


@dataclass(frozen=True)
class StagingCall:
    branch: str
    operations: tuple[SchemaOperation, ...]
    at: Timestamp
    user_id: str


class RecordingStagedSchemaChangeWriter(StagedSchemaChangeWriter):
    """Returns the staged schema change it was built with for each staging, and keeps each staging."""

    def __init__(self, *, staged: StagedSchemaChange) -> None:
        self.staged = staged
        self.calls: list[StagingCall] = []

    async def stage_schema_change(
        self, *, branch: str, operations: Sequence[SchemaOperation], at: Timestamp, user_id: str
    ) -> StagedSchemaChange:
        self.calls.append(StagingCall(branch=branch, operations=tuple(operations), at=at, user_id=user_id))
        return self.staged


class HeldStagedSchemaChangeWriter(RecordingStagedSchemaChangeWriter):
    """Holds each staging until a test sets `release`, then stages as its parent does.

    `waiting` is set once a staging waits.
    """

    def __init__(self, *, staged: StagedSchemaChange) -> None:
        super().__init__(staged=staged)
        self.waiting = asyncio.Event()
        self.release = asyncio.Event()

    async def stage_schema_change(
        self, *, branch: str, operations: Sequence[SchemaOperation], at: Timestamp, user_id: str
    ) -> StagedSchemaChange:
        self.waiting.set()
        await self.release.wait()
        return await super().stage_schema_change(branch=branch, operations=operations, at=at, user_id=user_id)


@dataclass(frozen=True)
class CandidateReadCall:
    branch_name: str
    schemas: tuple[SchemaRoot, ...]
    clears: SchemaFieldClears
    file_clears: tuple[SchemaFieldClears, ...]


class FixedStagingCandidateReader(StagingCandidateReader):
    """Returns the reading it was built with for each read, and keeps each read."""

    def __init__(self, *, reading: StagingCandidate) -> None:
        self.reading = reading
        self.calls: list[CandidateReadCall] = []

    async def read(
        self,
        *,
        branch_name: str,
        schemas: Sequence[SchemaRoot],
        clears: SchemaFieldClears,
        file_clears: Sequence[SchemaFieldClears],
    ) -> StagingCandidate:
        self.calls.append(
            CandidateReadCall(
                branch_name=branch_name, schemas=tuple(schemas), clears=clears, file_clears=tuple(file_clears)
            )
        )
        return self.reading


class FixedImpactRecordKindReader(ImpactRecordKindReader):
    """Returns the kinds it was built with for each impact, and no key for an impact it does not hold."""

    def __init__(self, *, kinds: Mapping[str, tuple[str, ...]]) -> None:
        self.kinds = dict(kinds)

    async def list_impact_record_kinds(self, *, impact_ids: Sequence[str]) -> dict[str, tuple[str, ...]]:
        return {impact_id: self.kinds[impact_id] for impact_id in impact_ids if impact_id in self.kinds}


@dataclass(frozen=True)
class DataChangeCheckCall:
    branch: str
    kinds: tuple[str, ...]
    since: Timestamp


class RecordingDataChangeChecker(DataChangeChecker):
    """Tells that a node changed when a kind asked for is one of its changed kinds, else returns its answer, and keeps each call."""

    def __init__(self, *, changed_kinds: Sequence[str], answer_without_change: bool | None = False) -> None:
        self.changed_kinds = frozenset(changed_kinds)
        self.answer_without_change = answer_without_change
        self.calls: list[DataChangeCheckCall] = []

    async def has_changed(self, *, branch: str, kinds: Sequence[str], since: Timestamp) -> bool | None:
        self.calls.append(DataChangeCheckCall(branch=branch, kinds=tuple(kinds), since=since))
        if not self.changed_kinds.isdisjoint(kinds):
            return True
        return self.answer_without_change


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
    """Returns the branch, the schema and the hash it was built with for each branch, by name.

    With an error, it raises it instead.
    """

    def __init__(
        self, *, states: Mapping[str, BranchSchemaState], journal: list[str], error: Exception | None = None
    ) -> None:
        self.states = dict(states)
        self.journal = journal
        self.error = error

    async def read(self, *, branch_name: str) -> BranchSchemaState:
        self.journal.append(READ_SCHEMA)
        if self.error is not None:
            raise self.error
        return self.states[branch_name]


class AcquireFailingLock(InfrahubLock):
    """A local lock whose acquire raises the error it was built with."""

    def __init__(self, *, name: str, ttl: int | None, renew: bool, error: Exception) -> None:
        super().__init__(name=name, ttl=ttl, renew=renew)
        self.error = error

    async def acquire(self) -> None:
        raise self.error


class AcquireFailingLockRegistry(InfrahubLockRegistry):
    """Local lock registry whose every lock raises the error it was built with when it is acquired."""

    def __init__(self, *, error: Exception) -> None:
        super().__init__(local_only=True)
        self.error = error

    def _create_lock(self, name: str, in_multi: bool, metrics: bool, ttl: int | None, renew: bool) -> InfrahubLock:
        return AcquireFailingLock(name=name, ttl=ttl, renew=renew, error=self.error)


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


READ_CANDIDATE = "read_candidate"
STORE_STAGED_CHANGE = "store_staged_change"
SEND_EVENT = "send_event"
SUBMIT_CALCULATION = "submit_calculation"


class CheckpointingStagingCandidateReader(FixedStagingCandidateReader):
    """Marks each read on the lock timeline, then reads as its parent does."""

    def __init__(self, *, reading: StagingCandidate, timeline: LockTimeline) -> None:
        super().__init__(reading=reading)
        self.timeline = timeline

    async def read(
        self,
        *,
        branch_name: str,
        schemas: Sequence[SchemaRoot],
        clears: SchemaFieldClears,
        file_clears: Sequence[SchemaFieldClears],
    ) -> StagingCandidate:
        self.timeline.checkpoint(READ_CANDIDATE)
        return await super().read(branch_name=branch_name, schemas=schemas, clears=clears, file_clears=file_clears)


class CheckpointingStagedSchemaChangeWriter(RecordingStagedSchemaChangeWriter):
    """Marks each staging on the lock timeline, then stages as its parent does."""

    def __init__(self, *, staged: StagedSchemaChange, timeline: LockTimeline) -> None:
        super().__init__(staged=staged)
        self.timeline = timeline

    async def stage_schema_change(
        self, *, branch: str, operations: Sequence[SchemaOperation], at: Timestamp, user_id: str
    ) -> StagedSchemaChange:
        self.timeline.checkpoint(STORE_STAGED_CHANGE)
        return await super().stage_schema_change(branch=branch, operations=operations, at=at, user_id=user_id)


class CheckpointingEventService(MemoryInfrahubEvent):
    """Marks each event on the lock timeline, then records it as its parent does."""

    def __init__(self, *, timeline: LockTimeline) -> None:
        super().__init__()
        self.timeline = timeline

    async def send(self, event: InfrahubEvent) -> None:
        self.timeline.checkpoint(SEND_EVENT)
        await super().send(event=event)


class CheckpointingWorkflow(ContextRecordingWorkflow):
    """Marks each submission on the lock timeline, then submits as its parent does."""

    def __init__(self, *, timeline: LockTimeline) -> None:
        super().__init__()
        self.timeline = timeline

    async def submit_workflow(
        self,
        workflow: WorkflowDefinition,
        context: InfrahubContext | EventContext | None = None,
        parameters: dict[str, Any] | None = None,
        tags: list[str] | None = None,
        priority: WorkflowPriority | None = None,
    ) -> WorkflowInfo:
        self.timeline.checkpoint(SUBMIT_CALCULATION)
        return await super().submit_workflow(
            workflow=workflow, context=context, parameters=parameters, tags=tags, priority=priority
        )
