from __future__ import annotations

import asyncio
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, override

from infrahub.core.schema_change.enums import SchemaChangeImpactStatus, SchemaChangeSource, SchemaChangeStatus
from infrahub.core.schema_change.factory import build_schema_replay_planner, build_staged_operation_checker
from infrahub.core.schema_change.impact.impact_builder import PlannedStepMigrationCounter, PlannedStepValidator
from infrahub.core.schema_change.impact.migration_dependency import MigrationCountDependencyDetector
from infrahub.core.schema_change.models import SchemaChange
from infrahub.core.schema_change.protocols import (
    ApplyStateReader,
    BranchRegistrySchemaReader,
    BranchSchemaOwnCacheReader,
    BranchSchemaStateReader,
    BranchStateReader,
    BranchWriteChecker,
    DataChangeChecker,
    ImpactCalculator,
    ImpactRecordKindReader,
    MigrationCounter,
    SchemaChangeStepPlanner,
    StagedApplyAnnouncer,
    StagedApplyStore,
    StagedImpactStore,
    StagedOperationFitChecker,
    StagedSchemaChangeDiscardStore,
    StagedSchemaChangeReader,
    StagedSchemaChangeWriter,
    StagedSchemaVersionReader,
    StagingCandidateReader,
    StepValidator,
)
from infrahub.core.schema_change.replay.deciders.conflict import MERGE_UNRESOLVED_CONFLICT_ADVICE
from infrahub.core.schema_change.repository import StagedSchemaChangeState
from infrahub.core.schema_change.staging.calculator import StagedImpactCalculator
from infrahub.core.schema_change.version_resolver import AppliedVersionReader
from infrahub.exceptions import BranchNotFoundError
from infrahub.lock import InfrahubLock, InfrahubLockRegistry
from tests.adapters.event import MemoryInfrahubEvent
from tests.adapters.workflow import ContextRecordingWorkflow
from tests.unit.core.schema_change.helpers import RELEASE_TIMEOUT_SECONDS

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Mapping, Sequence
    from typing import Any

    from infrahub.context import InfrahubContext
    from infrahub.core.branch import Branch
    from infrahub.core.migrations.query.selection import MigrationKindCount
    from infrahub.core.models import SchemaDiff, SchemaUpdateMigrationInfo, SchemaUpdateValidationResult
    from infrahub.core.path import SchemaPath
    from infrahub.core.schema import SchemaRoot
    from infrahub.core.schema.cleared_fields import SchemaFieldClears
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.enums import SchemaChangeStepDirection
    from infrahub.core.schema_change.impact.branch_schema_reader import BranchSchemaState
    from infrahub.core.schema_change.impact.impact_builder import BuiltImpact, ImpactCalculationFacts
    from infrahub.core.schema_change.models import SchemaChangeImpact, StagedOperationProblem
    from infrahub.core.schema_change.operations import SchemaOperation
    from infrahub.core.schema_change.replay.conflict_resolutions import SchemaConflictResolutions
    from infrahub.core.schema_change.replay.planner import PlannedStep, StoredSchemaChange
    from infrahub.core.schema_change.replay.validation_runner import ValidationOutcome
    from infrahub.core.schema_change.repository import (
        AppliedSchemaChangeVersion,
        StagedSchemaChange,
        StagedSchemaVersion,
        StartedApply,
    )
    from infrahub.core.schema_change.staging.apply_state import StagedApplyState
    from infrahub.core.schema_change.staging.calculator import StagedImpactOutcome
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
    scopes: Sequence[frozenset[str] | None] | None = None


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

    @override
    async def count(
        self,
        *,
        branch: Branch,
        previous_schema: SchemaBranch,
        new_schema: SchemaBranch,
        migrations: Sequence[SchemaUpdateMigrationInfo],
        at: Timestamp,
        scopes: Sequence[frozenset[str] | None] | None = None,
    ) -> list[tuple[MigrationKindCount, ...]]:
        self.calls.append(
            MigrationCountCall(
                branch=branch,
                previous_schema=previous_schema,
                new_schema=new_schema,
                migrations=list(migrations),
                at=at,
                scopes=scopes,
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

    A write to an impact that it does not hold, or that is neither waiting nor running, writes nothing. The first
    stage sets a waiting impact to running. With an error for a
    replacement, a task, a completion, a failure or a read, that call raises it instead.
    """

    def __init__(
        self,
        *,
        impact: SchemaChangeImpact | None,
        journal: list[str],
        errors: ImpactStoreErrors | None = None,
        replace_on_stage: str | None = None,
    ) -> None:
        self.impact = impact
        self.replace_on_stage = replace_on_stage
        self.stages: list[str] = []
        self.journal = journal
        self.errors = ImpactStoreErrors() if errors is None else errors
        self.replacements: list[ImpactReplacement] = []
        self.task_ids: list[str] = []
        self.completions: list[ImpactCompletion] = []
        self.failures: list[ImpactFailure] = []
        self.reads = 0

    def _is_unfinished(self, impact_id: str) -> bool:
        return (
            self.impact is not None
            and self.impact.uuid == impact_id
            and self.impact.status in {SchemaChangeImpactStatus.WAITING, SchemaChangeImpactStatus.RUNNING}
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
        if not self._is_unfinished(impact_id=impact_id):
            return False
        self.journal.append(STORE_TASK_ID)
        self.task_ids.append(task_id)
        return True

    async def set_impact_stage(self, *, impact_id: str, stage: str) -> bool:
        if stage == self.replace_on_stage:
            self.impact = None
        if self.impact is None or not self._is_unfinished(impact_id=impact_id):
            return False
        self.impact = replace(self.impact, status=SchemaChangeImpactStatus.RUNNING)
        self.stages.append(stage)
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
        if not self._is_unfinished(impact_id=impact_id):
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
        if not self._is_unfinished(impact_id=impact_id):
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


class SequencedStagedSchemaChangeReader(StagedSchemaChangeReader):
    """Returns the staged schema changes it was built with, one for each read in their order, then the last one again.

    A none in the sequence is a read that finds no staged schema change. It sets `read` at the first read.
    """

    def __init__(self, *, sequence: Sequence[StagedSchemaChangeState | None]) -> None:
        self.sequence = list(sequence)
        self.nbr_reads = 0
        self.read = asyncio.Event()

    async def get_staged_schema_change(self, *, branch: str) -> StagedSchemaChangeState | None:
        staged = self.sequence[min(self.nbr_reads, len(self.sequence) - 1)]
        self.nbr_reads += 1
        self.read.set()
        return staged


@dataclass(frozen=True)
class ApplyStateReadCall:
    branch: str
    operation_started_at: Timestamp | None
    now: Timestamp


class FixedApplyStateReader(ApplyStateReader):
    """Returns the state it was built with for every read, and keeps each read."""

    def __init__(self, *, state: StagedApplyState) -> None:
        self.state = state
        self.calls: list[ApplyStateReadCall] = []

    async def read(self, *, branch: str, operation_started_at: Timestamp | None, now: Timestamp) -> StagedApplyState:
        self.calls.append(ApplyStateReadCall(branch=branch, operation_started_at=operation_started_at, now=now))
        return self.state


class SteppingClock:
    """Returns `start`, then a time `step_seconds` later at each call, so each reader of the clock gets a later time."""

    def __init__(self, *, start: Timestamp, step_seconds: int) -> None:
        self.start = start
        self.step_seconds = step_seconds
        self.times: list[Timestamp] = []

    def __call__(self) -> Timestamp:
        time = self.start.add(seconds=self.step_seconds * len(self.times))
        self.times.append(time)
        return time


class RecordingDiscardStore(StagedSchemaChangeDiscardStore):
    """Returns whether it deletes, as it was built, for each discard, and keeps the branch and the ID of each one."""

    def __init__(self, *, deletes: bool) -> None:
        self.deletes = deletes
        self.discards: list[tuple[str, str]] = []

    async def discard_staged_schema_change(self, *, branch: str, schema_change_id: str) -> bool:
        self.discards.append((branch, schema_change_id))
        return self.deletes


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
    """Returns the staged schema change it was built with for each staging, and keeps each staging.

    Built with none, it answers each staging as a statement that found a running apply and stored nothing.
    """

    def __init__(self, *, staged: StagedSchemaChange | None) -> None:
        self.staged = staged
        self.calls: list[StagingCall] = []

    async def stage_schema_change(
        self, *, branch: str, operations: Sequence[SchemaOperation], at: Timestamp, user_id: str
    ) -> StagedSchemaChange | None:
        self.calls.append(StagingCall(branch=branch, operations=tuple(operations), at=at, user_id=user_id))
        return self.staged


class HeldStagedSchemaChangeWriter(RecordingStagedSchemaChangeWriter):
    """Holds each staging until a test sets `release`, then stages as its parent does.

    `waiting` is set once a staging waits.
    """

    def __init__(self, *, staged: StagedSchemaChange | None) -> None:
        super().__init__(staged=staged)
        self.waiting = asyncio.Event()
        self.release = asyncio.Event()

    async def stage_schema_change(
        self, *, branch: str, operations: Sequence[SchemaOperation], at: Timestamp, user_id: str
    ) -> StagedSchemaChange | None:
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
    """Returns the branch and the reading it was built with, and keeps the name of each branch read and each build.

    With a candidate error, a build raises it instead of returning the reading.
    """

    def __init__(self, *, reading: StagingCandidate, candidate_error: Exception | None = None) -> None:
        self.reading = reading
        self.candidate_error = candidate_error
        self.branch_reads: list[str] = []
        self.calls: list[CandidateReadCall] = []

    async def read_branch(self, *, branch_name: str) -> Branch:
        self.branch_reads.append(branch_name)
        return self.reading.branch

    async def build_candidate(
        self,
        *,
        branch: Branch,
        schemas: Sequence[SchemaRoot],
        clears: SchemaFieldClears,
        file_clears: Sequence[SchemaFieldClears],
    ) -> StagingCandidate:
        self.calls.append(
            CandidateReadCall(
                branch_name=branch.name, schemas=tuple(schemas), clears=clears, file_clears=tuple(file_clears)
            )
        )
        if self.candidate_error is not None:
            raise self.candidate_error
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


class FixedBranchSchemaReader(BranchSchemaStateReader, BranchSchemaOwnCacheReader, BranchRegistrySchemaReader):
    """Returns a copy of the schema it was built with for each branch, by name, with the branch and the hash, or that schema itself.

    A test changes `states` to give a branch another schema.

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
        state = self.states[branch_name]
        return replace(state, schema=state.schema.duplicate(name=branch_name))

    async def read_with_own_cache(self, *, branch_name: str) -> BranchSchemaState:
        self.journal.append(READ_SCHEMA)
        if self.error is not None:
            raise self.error
        state = self.states[branch_name]
        return replace(state, schema=state.schema.duplicate_with_own_cache(name=branch_name))

    async def refresh_registry(self, *, branch_name: str) -> SchemaBranch:
        self.journal.append(READ_SCHEMA)
        return self.states[branch_name].schema


class FixedStagedSchemaVersionReader(StagedSchemaVersionReader):
    """Returns the version it holds for each branch, and keeps the default branch named by each read.

    A test changes `versions` to give a branch another version, and removes a branch to read it as not stored.
    """

    def __init__(self, *, versions: Mapping[str, StagedSchemaVersion]) -> None:
        self.versions = dict(versions)
        self.default_branches: list[str] = []

    async def get_staged_schema_version(self, *, branch: str, default_branch: str) -> StagedSchemaVersion:
        self.default_branches.append(default_branch)
        if branch not in self.versions:
            raise BranchNotFoundError(identifier=branch)
        return self.versions[branch]


class SequencedStagedSchemaVersionReader(StagedSchemaVersionReader):
    """Returns the versions it was built with, one for each read in their order, then the last one again."""

    def __init__(self, *, sequence: Sequence[StagedSchemaVersion]) -> None:
        self.sequence = list(sequence)
        self.nbr_reads = 0

    async def get_staged_schema_version(self, *, branch: str, default_branch: str) -> StagedSchemaVersion:
        version = self.sequence[min(self.nbr_reads, len(self.sequence) - 1)]
        self.nbr_reads += 1
        return version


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


class LockingBranchSchemaReader(BranchSchemaStateReader):
    """Returns the schema it was built with for each branch under the schema lock of this process, as a reload does.

    With a gate, it sets `started` and waits for `released` before it takes the lock.
    """

    def __init__(
        self, *, states: Mapping[str, BranchSchemaState], lock_registry: InfrahubLockRegistry, is_gated: bool
    ) -> None:
        self.states = dict(states)
        self.lock_registry = lock_registry
        self.is_gated = is_gated
        self.started = asyncio.Event()
        self.released = asyncio.Event()

    async def read(self, *, branch_name: str) -> BranchSchemaState:
        if self.is_gated:
            self.started.set()
            await asyncio.wait_for(self.released.wait(), timeout=RELEASE_TIMEOUT_SECONDS)
        async with self.lock_registry.local_schema_lock():
            return self.states[branch_name]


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
APPLY_START_UPDATE = "apply_start_update"
APPLY_RESOLVE_VERSION = "apply_resolve_version"
APPLY_COMPLETE = "apply_complete"
APPLY_FAIL = "apply_fail"
ANNOUNCE_APPLIED = "announce_applied"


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
            await asyncio.wait_for(self.released.wait(), timeout=RELEASE_TIMEOUT_SECONDS)
        if self.error is not None:
            raise self.error
        return self.outcome


@dataclass(frozen=True)
class ApplyStartCall:
    schema_change_id: str
    branch: str
    at: Timestamp
    branch_schema_changed_at: Timestamp | None
    user_id: str


@dataclass(frozen=True)
class ApplyRefuseCall:
    application_id: str
    text: str
    user_id: str


@dataclass(frozen=True)
class ApplyStartUpdateCall:
    application_id: str
    at: Timestamp


@dataclass(frozen=True)
class ApplyCompleteCall:
    application_id: str
    version: int
    parent_id: str | None
    applied_at: Timestamp
    user_id: str


@dataclass(frozen=True)
class ApplyFailCall:
    application_id: str
    error: str
    user_id: str


type ApplyEndCall = ApplyRefuseCall | ApplyCompleteCall | ApplyFailCall
"""A call that ends the application of an apply."""

type ApplyStoreCall = ApplyStartCall | ApplyStartUpdateCall | ApplyEndCall


@dataclass(frozen=True)
class ApplyStoreErrors:
    """The error that each write of an apply store raises; none for a write that raises nothing."""

    refusal: Exception | None = None
    update_start: Exception | None = None
    completion: Exception | None = None
    failure: Exception | None = None


@dataclass(frozen=True)
class ApplyStoreProgress:
    """How far the writes of an apply store let an apply go."""

    is_start_gated: bool = False
    """Whether the start sets `start_entered` and waits for `start_released` before it returns."""

    is_update_started: bool = True
    """Whether the start of the update writes; when false, it returns false as for an application that is no longer running."""

    is_end_recorded: bool = True
    """Whether a refusal, a completion or a failure writes; when false, it returns false as for an application that is no longer running."""


class RecordingStagedApplyStore(StagedApplyStore):
    """Keeps each write, and returns the started apply it was built with.

    Without a started apply, the start returns none. With an error for a refusal, a start of the update, a completion
    or a failure, that write raises it after it is kept. The progress sets whether the start waits, and whether the
    start of the update and the writes that end the application write.
    """

    def __init__(
        self,
        *,
        started: StartedApply | None,
        journal: list[str],
        errors: ApplyStoreErrors | None = None,
        progress: ApplyStoreProgress | None = None,
    ) -> None:
        self.started = started
        self.progress = ApplyStoreProgress() if progress is None else progress
        self.journal = journal
        self.errors = ApplyStoreErrors() if errors is None else errors
        self.start_entered = asyncio.Event()
        self.start_released = asyncio.Event()
        self.calls: list[ApplyStoreCall] = []

    def _keep(self, method: str, call: ApplyStoreCall) -> None:
        self.journal.append(method)
        self.calls.append(call)

    async def start_staged_apply(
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
            ApplyStartCall(
                schema_change_id=schema_change_id,
                branch=branch,
                at=at,
                branch_schema_changed_at=branch_schema_changed_at,
                user_id=user_id,
            ),
        )
        if self.progress.is_start_gated:
            self.start_entered.set()
            await asyncio.wait_for(self.start_released.wait(), timeout=RELEASE_TIMEOUT_SECONDS)
        return self.started

    async def set_staged_apply_update_at(self, *, application_id: str, at: Timestamp) -> bool:
        self._keep(APPLY_START_UPDATE, ApplyStartUpdateCall(application_id=application_id, at=at))
        if self.errors.update_start is not None:
            raise self.errors.update_start
        return self.progress.is_update_started

    async def mark_staged_applied(
        self, *, application_id: str, version: int, parent_id: str | None, applied_at: Timestamp, user_id: str
    ) -> bool:
        self._keep(
            APPLY_COMPLETE,
            ApplyCompleteCall(
                application_id=application_id,
                version=version,
                parent_id=parent_id,
                applied_at=applied_at,
                user_id=user_id,
            ),
        )
        if self.errors.completion is not None:
            raise self.errors.completion
        return self.progress.is_end_recorded

    async def mark_staged_refused(self, *, application_id: str, text: str, user_id: str) -> bool:
        self._keep(APPLY_REFUSE, ApplyRefuseCall(application_id=application_id, text=text, user_id=user_id))
        if self.errors.refusal is not None:
            raise self.errors.refusal
        return self.progress.is_end_recorded

    async def mark_staged_failed(self, *, application_id: str, error: str, user_id: str) -> bool:
        self._keep(APPLY_FAIL, ApplyFailCall(application_id=application_id, error=error, user_id=user_id))
        if self.errors.failure is not None:
            raise self.errors.failure
        return self.progress.is_end_recorded


class FixedAppliedVersionReader(AppliedVersionReader):
    """Returns the highest applied version it was built with for every branch, and journals each read."""

    def __init__(self, *, highest: AppliedSchemaChangeVersion | None, journal: list[str]) -> None:
        self.highest = highest
        self.journal = journal

    async def get_highest_applied_version(self, *, branch: str) -> AppliedSchemaChangeVersion | None:
        self.journal.append(APPLY_RESOLVE_VERSION)
        return self.highest

    async def get_highest_applied_version_at(self, *, branch: str, at: Timestamp) -> AppliedSchemaChangeVersion | None:
        return None


@dataclass(frozen=True)
class AppliedAnnouncement:
    branch: Branch
    schema_change_id: str
    version: int
    diff: SchemaDiff
    context: InfrahubContext


class RecordingStagedApplyAnnouncer(StagedApplyAnnouncer):
    """Keeps each apply it is told of."""

    def __init__(self, *, journal: list[str], error: Exception | None = None) -> None:
        self.journal = journal
        self.error = error
        self.announcements: list[AppliedAnnouncement] = []

    async def announce_applied(
        self, *, branch: Branch, schema_change_id: str, version: int, diff: SchemaDiff, context: InfrahubContext
    ) -> None:
        self.journal.append(ANNOUNCE_APPLIED)
        self.announcements.append(
            AppliedAnnouncement(
                branch=branch, schema_change_id=schema_change_id, version=version, diff=diff, context=context
            )
        )
        if self.error is not None:
            raise self.error


READ_STAGING_BRANCH = "read_staging_branch"
READ_CANDIDATE = "read_candidate"
STORE_STAGED_CHANGE = "store_staged_change"
SEND_EVENT = "send_event"
SUBMIT_CALCULATION = "submit_calculation"


class CheckpointingStagingCandidateReader(FixedStagingCandidateReader):
    """Marks each branch read and each build on the lock timeline, then reads and builds as its parent does."""

    def __init__(self, *, reading: StagingCandidate, timeline: LockTimeline) -> None:
        super().__init__(reading=reading)
        self.timeline = timeline

    async def read_branch(self, *, branch_name: str) -> Branch:
        self.timeline.checkpoint(READ_STAGING_BRANCH)
        return await super().read_branch(branch_name=branch_name)

    async def build_candidate(
        self,
        *,
        branch: Branch,
        schemas: Sequence[SchemaRoot],
        clears: SchemaFieldClears,
        file_clears: Sequence[SchemaFieldClears],
    ) -> StagingCandidate:
        self.timeline.checkpoint(READ_CANDIDATE)
        return await super().build_candidate(branch=branch, schemas=schemas, clears=clears, file_clears=file_clears)


class CheckpointingStagedSchemaChangeWriter(RecordingStagedSchemaChangeWriter):
    """Marks each staging on the lock timeline, then stages as its parent does."""

    def __init__(self, *, staged: StagedSchemaChange, timeline: LockTimeline) -> None:
        super().__init__(staged=staged)
        self.timeline = timeline

    async def stage_schema_change(
        self, *, branch: str, operations: Sequence[SchemaOperation], at: Timestamp, user_id: str
    ) -> StagedSchemaChange | None:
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


@dataclass(frozen=True)
class CalculatorCollaborators:
    """The collaborators of a calculation that a test replaces; each one left out is the real one or a recording double."""

    operation_checker: StagedOperationFitChecker | None = None
    planner: SchemaChangeStepPlanner | None = None
    validator: StepValidator | None = None
    counter: MigrationCounter | None = None


REAL_CALCULATOR_COLLABORATORS = CalculatorCollaborators()


def build_staged_impact_calculator(
    *,
    impacts: StagedImpactStore,
    schema_changes: StagedSchemaChangeReader,
    schema_reader: BranchSchemaStateReader,
    lock_registry: InfrahubLockRegistry,
    collaborators: CalculatorCollaborators = REAL_CALCULATOR_COLLABORATORS,
) -> StagedImpactCalculator:
    """Return a calculator of the impact of a staged schema change, with the supplied collaborators."""
    return StagedImpactCalculator(
        impacts=impacts,
        schema_changes=schema_changes,
        schema_reader=schema_reader,
        operation_checker=build_staged_operation_checker()
        if collaborators.operation_checker is None
        else collaborators.operation_checker,
        planner=build_schema_replay_planner(unresolved_conflict_advice=MERGE_UNRESOLVED_CONFLICT_ADVICE)
        if collaborators.planner is None
        else collaborators.planner,
        step_validator=PlannedStepValidator(
            validation_runner=RecordingStepValidator() if collaborators.validator is None else collaborators.validator,
        ),
        migration_counter=PlannedStepMigrationCounter(
            dependency_detector=MigrationCountDependencyDetector(),
            migration_counter=RecordingMigrationCounter() if collaborators.counter is None else collaborators.counter,
        ),
        lock_registry=lock_registry,
        lock_ttl_seconds=LOCK_TTL_SECONDS,
        impact_check_interval_seconds=IMPACT_CHECK_INTERVAL_SECONDS,
        default_branch_name=DEFAULT_BRANCH_NAME,
    )
