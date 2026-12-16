from __future__ import annotations

import asyncio
import contextvars
import logging
import re
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING
from uuid import UUID

import pytest

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.context import InfrahubContext
from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.constants import SchemaPathType
from infrahub.core.models import SchemaBranchHash
from infrahub.core.path import SchemaPath
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.schema.update_coordinator import WorkflowMigrations
from infrahub.core.schema_change.constants import (
    SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE,
    SCHEMA_CHANGE_STAGED_IMPACT_LOCK_NAMESPACE,
)
from infrahub.core.schema_change.enums import (
    SchemaChangeInvalidOperationReason,
    SchemaChangeSource,
    SchemaChangeStatus,
    SchemaChangeStepDirection,
    SchemaChangeValidationResult,
    SchemaOperationSection,
)
from infrahub.core.schema_change.factory import build_schema_replay_planner, build_staged_operation_checker
from infrahub.core.schema_change.impact_repository import build_running_staged_impact
from infrahub.core.schema_change.models import SchemaChange, StagedOperationProblem
from infrahub.core.schema_change.replay.conflict_resolutions import SchemaConflictResolutions
from infrahub.core.schema_change.replay.planner import StoredSchemaChange
from infrahub.core.schema_change.replay.validation_runner import ValidationOutcome
from infrahub.core.schema_change.repository import AppliedSchemaChangeVersion, StagedSchemaChangeState, StartedApply
from infrahub.core.schema_change.staging.applier import (
    AppliedStagedChange,
    StagedApplyResult,
    StagedApplyStatus,
    StagedSchemaChangeApplier,
    UnappliedStagedChange,
)
from infrahub.core.schema_change.staging.apply_admission import StagedApplyAdmission
from infrahub.core.schema_change.staging.apply_gate import StagedApplyGate
from infrahub.core.schema_change.staging.apply_lock_reader import StagedApplyLockReader
from infrahub.core.schema_change.staging.apply_locks import StagedApplyLocks
from infrahub.core.schema_change.staging.apply_planner import StagedApplyPlanner
from infrahub.core.schema_change.staging.branch_schema_reader import BranchSchemaState
from infrahub.core.schema_change.staging.calculator import StagedImpactCalculator, StagedImpactOutcome
from infrahub.core.schema_change.staging.impact_builder import SchemaChangeImpactBuilder
from infrahub.core.schema_change.staging.migration_dependency import MigrationCountDependencyDetector
from infrahub.core.schema_change.version_resolver import SchemaChangeVersion, SchemaChangeVersionResolver
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import (
    BranchNeedsRebaseError,
    DatabaseError,
    MigrationError,
    SchemaChangeRecordNotFoundError,
    SchemaUpdateRollbackError,
)
from infrahub.lock import GLOBAL_SCHEMA_LOCK, InfrahubLockRegistry
from tests.adapters.cache import MemoryCache
from tests.adapters.worker_liveness import StaticWorkerLiveness
from tests.constants import TestKind
from tests.helpers.log import find_logged_events
from tests.unit.core.schema_change.helpers import (
    EXECUTOR_EXECUTE,
    GatedSchemaUpdateExecutor,
    SchemaApplicationCall,
    stated,
)
from tests.unit.core.schema_change.replay.helpers import add_element, set_element_property
from tests.unit.core.schema_change.staging.helpers import (
    ANNOUNCE_APPLIED,
    APPLY_COMPLETE,
    APPLY_REPLACEMENT,
    APPLY_RESOLVE_VERSION,
    APPLY_START,
    APPLY_START_UPDATE,
    CALCULATE_IMPACT,
    CHECK_BRANCH_STATUS,
    MARK_APPLY_FAILED,
    MARK_APPLYING,
    READ_BRANCH,
    READ_SCHEMA,
    REOPEN_BRANCH,
    REPLACE_IMPACT,
    AppliedAnnouncement,
    ApplyCompleteCall,
    ApplyEndCall,
    ApplyFailCall,
    ApplyRefuseCall,
    ApplyStartCall,
    ApplyStartUpdateCall,
    ApplyStoreErrors,
    ApplyStoreProgress,
    BranchStatusChange,
    FixedAppliedVersionReader,
    FixedBranchReader,
    FixedBranchSchemaReader,
    FixedBranchWriteChecker,
    FixedImpactCalculator,
    ImpactCalculationCall,
    ImpactReplacement,
    ImpactStoreErrors,
    LockingBranchSchemaReader,
    RecordingImpactStore,
    RecordingMigrationCounter,
    RecordingStagedApplyAnnouncer,
    RecordingStagedApplyBranchStatusWriter,
    RecordingStagedApplyStore,
    RecordingStepValidator,
    SequencedStagedSchemaChangeReader,
    SteppingClock,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.schema_change.models import SchemaChangeImpact
    from infrahub.core.schema_change.operations import SchemaOperation
    from infrahub.core.schema_change.replay.planner import PlannedStep

ATTRIBUTES = SchemaOperationSection.ATTRIBUTES
BRANCH_NAME = "device-serials"
DEFAULT_BRANCH_NAME = "main"
BRANCH_UUID = UUID("3b1f0c52-9d2e-4c61-8a47-5e0d9b7c1a20")
BRANCHED_FROM = "2026-03-01T08:00:00.000000Z"
SCHEMA_CHANGED_AT = "2026-03-01T12:00:00.000000Z"
STAGED_AT = "2026-03-02T09:00:00.000000Z"
NOW = Timestamp("2026-03-03T10:00:00.000000Z")
STARTED_AT = Timestamp("2026-03-03T10:00:00.000000Z")
UPDATE_AT = Timestamp("2026-03-03T10:01:00.000000Z")
CLOCK_STEP_SECONDS = 60
USER_ID = "a1b2c3d4-0000-4000-8000-000000000001"
SCHEMA_CHANGE_ID = "18a2cd60-2222-4a6b-9c3d-2e4f6a8b0c1d"
REPLACING_SCHEMA_CHANGE_ID = "18a2cd60-6666-4a6b-9c3d-2e4f6a8b0c1d"
PARENT_ID = "18a2cd60-0000-4a6b-9c3d-2e4f6a8b0c1d"
APPLICATION_ID = "7d4e2a91-4444-4c1b-b5d6-9a8f7e6d5c4b"
STEP_ID = "2c9b8e7f-5555-4d3a-a1b2-0f1e2d3c4b5a"
TASK_ID = "0d9f6c1e-3333-4b7a-8e21-6f5a4c3b2a10"
BACKGROUND_TASK_ID = "0d9f6c1e-7777-4b7a-8e21-6f5a4c3b2a10"
ACTIVE_WORKER_ID = "task-worker-1"
BRANCH_SCHEMA_HASH = "8f2b6d0c41a9e7355be1c0d47a96f213"
UPDATED_HASH = "c41d7e90a2b3f568"
VERSION = SchemaChangeVersion(version=4, parent_id=PARENT_ID)
GRACE_PERIOD_SECONDS = 60
LOCK_TTL_SECONDS = 60
WAIT_TIMEOUT_SECONDS = 10
"""The longest a test waits for the apply or a double to reach a point, so a regression fails instead of hanging."""

OPTIONAL_UPDATE = "attribute.optional.update"
MIGRATION_FAILURE = "The migration node.attribute.add failed on 2 nodes"
DATABASE_ERROR = "Unable to connect to the database at bolt://database:7687"
CALCULATION_ERROR = "The calculation failed while running the validations. The log of its task holds the details."
REBASE_ERROR = f"Branch {BRANCH_NAME} must be rebased before any updates can be made"
NO_STAGED_CHANGE = f"No schema change is staged on branch '{BRANCH_NAME}'."
REPLACED_CHANGE = (
    f"The schema change '{SCHEMA_CHANGE_ID}' is not the one staged on branch '{BRANCH_NAME}'. "
    "Read the staged schema change of the branch again, and review it before you apply or discard it."
)
NOT_STAGED_CHANGE = (
    f"The schema change '{REPLACING_SCHEMA_CHANGE_ID}' is not the one staged on branch '{BRANCH_NAME}'. "
    "Read the staged schema change of the branch again, and review it before you apply or discard it."
)
APPLY_RUNNING = (
    f"An apply of the schema change staged on branch '{BRANCH_NAME}' is running. "
    "Wait until the task 'Apply the staged schema change' of the branch ends, then retry."
)
APPLY_STOPPED_WITHOUT_LOCK = (
    f"An apply of the schema change staged on branch '{BRANCH_NAME}' stopped before it ended, "
    f"and no worker holds its lock. Run 'infrahub recover apply {BRANCH_NAME} --force' to roll it back."
)
APPLY_LEFT_RUNNING = (
    f"An earlier apply of the schema change staged on branch '{BRANCH_NAME}' is still recorded as running, "
    f"but it no longer holds the lock of the apply. Run 'infrahub recover apply {BRANCH_NAME} --force' to roll it back."
)
APPLY_CANCELLED = "The apply was cancelled before it changed the schema of the branch."
APPLY_ENDED = (
    "The records of the apply were ended or deleted before its update started, so the schema of the branch was not "
    "changed."
)
NOT_CALCULATED = "The impact of the staged schema change could not be calculated."
FAILING_VALIDATIONS_ADVICE = "Fix the objects that fail these validations, and apply again."
STAGE_AGAIN_ADVICE = "Stage the schema change again."
CANCELLED_APPLY_FAILURE_EVENT = "The apply of a staged schema change failed after it was cancelled"
UNRECORDED_END_EVENT = (
    "The end of the apply of a staged schema change was not recorded, because its application is no longer running"
)

ADD_SERIAL = add_element(
    kind=TestKind.DEVICE, section=ATTRIBUTES, definition={"name": "serial", "kind": "Text", "optional": True}
)
REQUIRE_PART_NUMBER = set_element_property(
    kind=TestKind.DEVICE, section=ATTRIBUTES, name="part_number", property_name="optional", value=False
)
STARTED = StartedApply(schema_change_id=SCHEMA_CHANGE_ID, application_id=APPLICATION_ID, step_id=STEP_ID)


def build_failed_validation(field_name: str, nbr_failing_nodes: int, position: int) -> ValidationOutcome:
    return ValidationOutcome(
        constraint_name=OPTIONAL_UPDATE,
        schema_path=SchemaPath(
            path_type=SchemaPathType.ATTRIBUTE,
            schema_kind=TestKind.DEVICE,
            field_name=field_name,
            property_name="optional",
        ),
        result=SchemaChangeValidationResult.FAILED,
        error=None,
        failing_nodes_total=nbr_failing_nodes,
        failing_node_ids=("18a2cd60-1111-4a6b-9c3d-2e4f6a8b0c1d",),
        failing_node_details=("The node has no value",),
        causes=(stated(position=position),),
    )


PART_NUMBER_FAILED = build_failed_validation(field_name="part_number", nbr_failing_nodes=12, position=1)
SERIAL_FAILED = build_failed_validation(field_name="serial", nbr_failing_nodes=1, position=0)
PART_NUMBER_PASSED = replace(
    PART_NUMBER_FAILED,
    result=SchemaChangeValidationResult.PASSED,
    failing_nodes_total=0,
    failing_node_ids=(),
    failing_node_details=(),
)


def build_staged(
    operations: Sequence[SchemaOperation],
    running_apply_started_at: Timestamp | None = None,
    schema_change_id: str = SCHEMA_CHANGE_ID,
) -> StagedSchemaChangeState:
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


def plan_step(schema: SchemaBranch, operations: Sequence[SchemaOperation]) -> PlannedStep:
    """Return the step that the planner of a staged schema change plans for the operations on the schema."""
    (step,) = build_schema_replay_planner().plan_direction(
        direction=SchemaChangeStepDirection.DIRECT,
        saves_schema=True,
        base_schema=schema,
        target_schema=schema,
        target_changes=[],
        changes=[
            StoredSchemaChange(
                schema_change_id=SCHEMA_CHANGE_ID,
                version=0,
                summary="Add the serial of a device",
                source=SchemaChangeSource.USER,
                operations=tuple(operations),
            )
        ],
        resolutions=SchemaConflictResolutions(),
    )
    return step


def build_branch() -> Branch:
    return Branch(
        name=BRANCH_NAME,
        uuid=BRANCH_UUID,
        branched_from=BRANCHED_FROM,
        schema_changed_at=SCHEMA_CHANGED_AT,
        schema_hash=SchemaBranchHash(main=UPDATED_HASH),
    )


def build_version_resolver(journal: list[str]) -> SchemaChangeVersionResolver:
    """Return a resolver that gives `VERSION` to the next schema change of the branch."""
    return SchemaChangeVersionResolver(
        repository=FixedAppliedVersionReader(
            highest=AppliedSchemaChangeVersion(schema_change_id=PARENT_ID, version=VERSION.version - 1),
            journal=journal,
        ),
        default_branch_name=DEFAULT_BRANCH_NAME,
    )


def build_gate(
    schema_changes: SequencedStagedSchemaChangeReader, lock_registry: InfrahubLockRegistry
) -> StagedApplyGate:
    return StagedApplyGate(
        schema_changes=schema_changes,
        branch_reader=FixedBranchReader(branches=[build_branch()], journal=[]),
        lock_reader=StagedApplyLockReader(
            cache=MemoryCache(),
            lock_registry=lock_registry,
            worker_liveness=StaticWorkerLiveness(active_worker_ids={ACTIVE_WORKER_ID}),
            grace_period_seconds=GRACE_PERIOD_SECONDS,
            clock=SteppingClock(start=NOW, step_seconds=0),
        ),
    )


@dataclass(frozen=True)
class ApplySetup:
    """What an apply finds stored, and what its collaborators return or raise."""

    operations: Sequence[SchemaOperation] | None = (ADD_SERIAL, REQUIRE_PART_NUMBER)
    """The operations of the schema change staged on the branch; none when the branch has none staged."""

    requested_schema_change_id: str = SCHEMA_CHANGE_ID
    running_apply_started_at: Timestamp | None = None
    staged_under_lock: StagedSchemaChangeState | None = None
    """What the read under the locks finds; none for what the read before the locks found."""

    outcome: StagedImpactOutcome | None = None
    """What the calculation returns; none for the planned step of the operations with validations that passed."""

    is_calculation_gated: bool = False
    is_start_gated: bool = False
    calculation_error: Exception | None = None
    status_error: Exception | None = None
    is_apply_started: bool = True
    is_update_started: bool = True
    is_impact_stored: bool = True
    impact_replacement_error: Exception | None = None
    update_error: Exception | None = None
    store_errors: ApplyStoreErrors | None = None
    is_end_recorded: bool = True


@dataclass
class Apply:
    """An applier of the schema change staged on a branch, with the doubles that it reads and writes."""

    applier: StagedSchemaChangeApplier
    branch: Branch
    impact: SchemaChangeImpact
    step: PlannedStep | None
    journal: list[str]
    impacts: RecordingImpactStore
    calculator: FixedImpactCalculator
    store: RecordingStagedApplyStore
    executor: GatedSchemaUpdateExecutor
    executor_calls: list[SchemaApplicationCall]
    announcer: RecordingStagedApplyAnnouncer
    branch_status: RecordingStagedApplyBranchStatusWriter
    lock_registry: InfrahubLockRegistry
    staged_reader: SequencedStagedSchemaChangeReader
    clock: SteppingClock
    context: InfrahubContext
    requested_schema_change_id: str

    async def run(self) -> StagedApplyResult:
        return await self.applier.apply(
            branch_name=BRANCH_NAME,
            schema_change_id=self.requested_schema_change_id,
            user_id=USER_ID,
            migrations_run=WorkflowMigrations(context=self.context),
            task_id=TASK_ID,
        )

    def recorded(self) -> list[ApplyEndCall]:
        """Return each call that ended the application of the apply, in their order."""
        return [
            call for call in self.store.calls if isinstance(call, ApplyRefuseCall | ApplyCompleteCall | ApplyFailCall)
        ]


def build_apply(*, schema: SchemaBranch, setup: ApplySetup) -> Apply:
    journal: list[str] = []
    branch = build_branch()
    impact = build_running_staged_impact(branch=BRANCH_NAME, at=Timestamp(STAGED_AT), user_id=USER_ID)
    step = None if setup.operations is None else plan_step(schema=schema, operations=setup.operations)
    outcome = setup.outcome
    if outcome is None:
        outcome = StagedImpactOutcome(is_stored=True, validations=(PART_NUMBER_PASSED,), step=step)
    calculator = FixedImpactCalculator(
        outcome=outcome, journal=journal, error=setup.calculation_error, is_gated=setup.is_calculation_gated
    )
    impacts = RecordingImpactStore(
        impact=impact if setup.is_impact_stored else None,
        journal=journal,
        errors=ImpactStoreErrors(replacement=setup.impact_replacement_error),
    )
    store = RecordingStagedApplyStore(
        started=STARTED if setup.is_apply_started else None,
        journal=journal,
        errors=setup.store_errors,
        progress=ApplyStoreProgress(
            is_start_gated=setup.is_start_gated,
            is_update_started=setup.is_update_started,
            is_end_recorded=setup.is_end_recorded,
        ),
    )
    executor_calls: list[SchemaApplicationCall] = []
    executor = GatedSchemaUpdateExecutor(calls=executor_calls, updated_hash=UPDATED_HASH, error=setup.update_error)
    announcer = RecordingStagedApplyAnnouncer(journal=journal)
    branch_status = RecordingStagedApplyBranchStatusWriter(journal=journal)
    lock_registry = InfrahubLockRegistry(local_only=True)
    clock = SteppingClock(start=STARTED_AT, step_seconds=CLOCK_STEP_SECONDS)
    context = InfrahubContext.init(
        branch=branch, account=AccountSession(auth_type=AuthType.JWT, authenticated=True, account_id=USER_ID)
    )
    staged = (
        None
        if setup.operations is None
        else build_staged(operations=setup.operations, running_apply_started_at=setup.running_apply_started_at)
    )
    staged_reader = SequencedStagedSchemaChangeReader(
        sequence=[staged] if setup.staged_under_lock is None else [staged, setup.staged_under_lock]
    )
    applier = StagedSchemaChangeApplier(
        admission=StagedApplyAdmission(
            gate=build_gate(schema_changes=staged_reader, lock_registry=lock_registry),
            branch_reader=FixedBranchReader(branches=[branch], journal=journal),
            status_checker=FixedBranchWriteChecker(journal=journal, error=setup.status_error),
            schema_reader=FixedBranchSchemaReader(
                states={BRANCH_NAME: BranchSchemaState(branch=branch, schema=schema, schema_hash=BRANCH_SCHEMA_HASH)},
                journal=journal,
            ),
        ),
        locks=StagedApplyLocks(lock_registry=lock_registry, impact_lock_ttl_seconds=LOCK_TTL_SECONDS),
        planner=StagedApplyPlanner(impacts=impacts, calculator=calculator),
        store=store,
        version_resolver=build_version_resolver(journal=journal),
        update_executor=executor,
        announcer=announcer,
        branch_status=branch_status,
        clock=clock,
    )
    return Apply(
        applier=applier,
        branch=branch,
        impact=impact,
        step=step,
        journal=journal,
        impacts=impacts,
        calculator=calculator,
        store=store,
        executor=executor,
        executor_calls=executor_calls,
        announcer=announcer,
        branch_status=branch_status,
        lock_registry=lock_registry,
        staged_reader=staged_reader,
        clock=clock,
        context=context,
        requested_schema_change_id=setup.requested_schema_change_id,
    )


async def wait_for_the_locks(apply: Apply) -> None:
    """Wait until the apply waits for a lock that the test holds or runs past it.

    Nothing between the read of the staged change and the locks suspends the apply, and a free local lock is taken at
    once, so the apply resumes the test only once a lock suspends it.
    """
    await asyncio.wait_for(apply.staged_reader.read.wait(), timeout=WAIT_TIMEOUT_SECONDS)


async def assert_every_lock_released(apply: Apply) -> None:
    impact_lock = apply.lock_registry.get(
        name=BRANCH_NAME, namespace=SCHEMA_CHANGE_STAGED_IMPACT_LOCK_NAMESPACE, ttl=LOCK_TTL_SECONDS, renew=True
    )
    apply_lock = apply.lock_registry.get(name=BRANCH_NAME, namespace=SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE)
    schema_lock = apply.lock_registry.get(name=GLOBAL_SCHEMA_LOCK)
    assert (await impact_lock.locked(), await apply_lock.locked(), await schema_lock.locked()) == (False, False, False)


async def test_valid_change_is_started_calculated_updated_and_completed_then_announced(
    equivalence_base_schema: SchemaBranch,
) -> None:
    apply = build_apply(schema=equivalence_base_schema, setup=ApplySetup())
    apply.executor.released.set()

    result = await apply.run()

    assert apply.step is not None
    assert apply.step.candidate is not None
    assert apply.journal == [
        READ_BRANCH,
        CHECK_BRANCH_STATUS,
        READ_SCHEMA,
        MARK_APPLYING,
        APPLY_START,
        REPLACE_IMPACT,
        CALCULATE_IMPACT,
        APPLY_START_UPDATE,
        APPLY_RESOLVE_VERSION,
        APPLY_COMPLETE,
        REOPEN_BRANCH,
        ANNOUNCE_APPLIED,
    ]
    assert apply.store.calls[0] == ApplyStartCall(
        schema_change_id=SCHEMA_CHANGE_ID,
        branch=BRANCH_NAME,
        at=STARTED_AT,
        branch_schema_changed_at=Timestamp(SCHEMA_CHANGED_AT),
        user_id=USER_ID,
    )
    assert apply.impacts.replacements == [
        ImpactReplacement(
            branch=BRANCH_NAME,
            schema_change_id=SCHEMA_CHANGE_ID,
            at=STARTED_AT,
            user_id=USER_ID,
            purpose=APPLY_REPLACEMENT,
        )
    ]
    assert apply.calculator.calls == [
        ImpactCalculationCall(branch_name=BRANCH_NAME, impact_id=apply.impact.uuid, task_id=TASK_ID)
    ]
    assert apply.announcer.announcements == [
        AppliedAnnouncement(
            branch=apply.branch,
            schema_change_id=SCHEMA_CHANGE_ID,
            version=VERSION.version,
            diff=apply.step.candidate.validation.diff,
            context=apply.context,
        )
    ]
    assert result == AppliedStagedChange(version=VERSION.version, schema_hash=UPDATED_HASH)
    await assert_every_lock_released(apply)


async def test_update_migrations_and_completion_run_at_a_timestamp_taken_after_the_calculation_which_the_step_stores(
    equivalence_base_schema: SchemaBranch,
) -> None:
    apply = build_apply(schema=equivalence_base_schema, setup=ApplySetup())
    apply.executor.released.set()

    await apply.run()

    assert apply.step is not None
    assert apply.step.candidate is not None
    (execution,) = [call.arguments for call in apply.executor_calls if call.method == EXECUTOR_EXECUTE]
    assert {key: value for key, value in execution.items() if key not in {"origin_schema", "rollback_schema"}} == {
        "branch": apply.branch,
        "candidate_schema": apply.step.candidate.schema,
        "at": UPDATE_AT,
        "context": apply.context,
        "diff": apply.step.candidate.validation.diff,
        "migrations": apply.step.candidate.validation.migrations,
        "limit": [TestKind.DEVICE],
        "user_id": USER_ID,
        "step_id": STEP_ID,
    }
    update_calls = [call for call in apply.store.calls if isinstance(call, ApplyStartUpdateCall | ApplyCompleteCall)]
    assert update_calls == [
        ApplyStartUpdateCall(application_id=APPLICATION_ID, at=UPDATE_AT),
        ApplyCompleteCall(
            application_id=APPLICATION_ID,
            version=VERSION.version,
            parent_id=VERSION.parent_id,
            applied_at=UPDATE_AT,
            user_id=USER_ID,
        ),
    ]
    assert apply.clock.times == [STARTED_AT, UPDATE_AT]


async def test_update_receives_a_copy_of_the_schema_of_the_branch_as_its_origin_and_rollback_schema(
    equivalence_base_schema: SchemaBranch,
) -> None:
    apply = build_apply(schema=equivalence_base_schema, setup=ApplySetup())
    apply.executor.released.set()

    await apply.run()

    assert apply.step is not None
    assert apply.step.origin_schema is not None
    (execution,) = [call.arguments for call in apply.executor_calls if call.method == EXECUTOR_EXECUTE]
    origin_schema = execution["origin_schema"]
    assert isinstance(origin_schema, SchemaBranch)
    assert execution["rollback_schema"] is origin_schema
    assert origin_schema is not apply.step.origin_schema
    assert origin_schema.get_hash() == apply.step.origin_schema.get_hash()


async def test_node_created_on_the_branch_during_the_calculation_is_older_than_the_update(
    equivalence_base_schema: SchemaBranch,
) -> None:
    apply = build_apply(schema=equivalence_base_schema, setup=ApplySetup(is_calculation_gated=True))
    apply.executor.released.set()
    running = asyncio.create_task(apply.run())
    await asyncio.wait_for(apply.calculator.started.wait(), timeout=WAIT_TIMEOUT_SECONDS)
    node_created_at = apply.clock()
    apply.calculator.released.set()

    result = await asyncio.wait_for(running, timeout=WAIT_TIMEOUT_SECONDS)

    (execution,) = [call.arguments for call in apply.executor_calls if call.method == EXECUTOR_EXECUTE]
    update_at = execution["at"]
    assert isinstance(update_at, Timestamp)
    assert STARTED_AT < node_created_at < update_at
    assert isinstance(result, AppliedStagedChange)


@dataclass(frozen=True)
class RefusedByImpactCase:
    name: str
    outcome: StagedImpactOutcome
    expected_text: str


REFUSED_BY_IMPACT_CASES: list[RefusedByImpactCase] = [
    RefusedByImpactCase(
        name="operations_that_no_longer_fit",
        outcome=StagedImpactOutcome(
            is_stored=True,
            invalid_operations=(
                StagedOperationProblem(
                    position=0,
                    reason=SchemaChangeInvalidOperationReason.ELEMENT_EXISTS,
                    current_value={"name": "serial"},
                ),
                StagedOperationProblem(
                    position=1, reason=SchemaChangeInvalidOperationReason.ELEMENT_REMOVED, current_value=None
                ),
                StagedOperationProblem(
                    position=2, reason=SchemaChangeInvalidOperationReason.VALUE_CHANGED, current_value="S/N"
                ),
            ),
        ),
        expected_text=(
            "The operation at position 0 of the staged schema change no longer fits the schema of the branch: the "
            "kind, attribute or relationship that it adds, or the name that it renames a kind to, is already in the "
            "schema.\n"
            "The operation at position 1 of the staged schema change no longer fits the schema of the branch: the "
            "kind, attribute or relationship that it changes is no longer in the schema.\n"
            "The operation at position 2 of the staged schema change no longer fits the schema of the branch: the "
            "property that it changes no longer has the previous value stored in the operation.\n"
            f"{STAGE_AGAIN_ADVICE}"
        ),
    ),
    RefusedByImpactCase(
        name="operations_that_produce_an_invalid_schema",
        outcome=StagedImpactOutcome(
            is_stored=True, schema_error="Unable to find the schema 'TestingRack' in the registry"
        ),
        expected_text=(
            "The schema that the staged schema change produces is not valid: "
            "Unable to find the schema 'TestingRack' in the registry\n"
            f"{STAGE_AGAIN_ADVICE}"
        ),
    ),
    RefusedByImpactCase(
        name="validations_that_did_not_pass",
        outcome=StagedImpactOutcome(
            is_stored=True, validations=(SERIAL_FAILED, PART_NUMBER_PASSED, PART_NUMBER_FAILED, SERIAL_FAILED)
        ),
        expected_text=(
            "The validation attribute.optional.update of the attribute 'serial' of 'TestingDevice' failed for 1 object. "
            "Cause: the added attribute 'serial' of 'TestingDevice'.\n"
            "The validation attribute.optional.update of the attribute 'part_number' of 'TestingDevice' failed for "
            "12 objects. Cause: the change of 'optional' on the attribute 'part_number' of 'TestingDevice'.\n"
            f"{FAILING_VALIDATIONS_ADVICE}"
        ),
    ),
]


@pytest.mark.parametrize("case", REFUSED_BY_IMPACT_CASES, ids=lambda case: case.name)
async def test_apply_is_refused_through_the_store_and_nothing_is_updated_for(
    equivalence_base_schema: SchemaBranch, case: RefusedByImpactCase
) -> None:
    apply = build_apply(schema=equivalence_base_schema, setup=ApplySetup())
    apply.calculator.outcome = replace(case.outcome, step=apply.step if case.outcome.validations else None)

    result = await apply.run()

    assert apply.recorded() == [
        ApplyRefuseCall(application_id=APPLICATION_ID, text=case.expected_text, user_id=USER_ID)
    ]
    assert (apply.executor_calls, apply.announcer.announcements) == ([], [])
    assert result == UnappliedStagedChange(status=StagedApplyStatus.REFUSED, error=case.expected_text)
    await assert_every_lock_released(apply)


async def test_step_that_the_planner_refuses_is_refused_with_its_refusal(equivalence_base_schema: SchemaBranch) -> None:
    apply = build_apply(schema=equivalence_base_schema, setup=ApplySetup())
    assert apply.step is not None
    refusal = "'not_supported': TestingDevice branch None"
    refused_step = replace(apply.step, candidate=None, refusal=refusal)
    apply.calculator.outcome = StagedImpactOutcome(is_stored=True, step=refused_step, error=refusal)
    expected_text = f"{refusal}\n{STAGE_AGAIN_ADVICE}"

    result = await apply.run()

    assert apply.recorded() == [ApplyRefuseCall(application_id=APPLICATION_ID, text=expected_text, user_id=USER_ID)]
    assert apply.executor_calls == []
    assert result == UnappliedStagedChange(status=StagedApplyStatus.REFUSED, error=expected_text)


async def test_refusal_that_cannot_be_recorded_raises_its_error_and_records_no_failure(
    equivalence_base_schema: SchemaBranch,
) -> None:
    apply = build_apply(
        schema=equivalence_base_schema,
        setup=ApplySetup(
            outcome=StagedImpactOutcome(is_stored=True, validations=(PART_NUMBER_FAILED,)),
            store_errors=ApplyStoreErrors(refusal=DatabaseError(message=DATABASE_ERROR)),
        ),
    )

    with pytest.raises(DatabaseError, match=f"^{re.escape(DATABASE_ERROR)}$"):
        await apply.run()

    assert apply.recorded() == [
        ApplyRefuseCall(
            application_id=APPLICATION_ID,
            text="The validation attribute.optional.update of the attribute 'part_number' of 'TestingDevice' failed "
            "for 12 objects. Cause: the change of 'optional' on the attribute 'part_number' of 'TestingDevice'.\n"
            f"{FAILING_VALIDATIONS_ADVICE}",
            user_id=USER_ID,
        )
    ]
    assert apply.executor_calls == []
    await assert_every_lock_released(apply)


async def test_update_that_raises_is_recorded_as_failed_with_its_error_is_not_announced_and_raises_again(
    equivalence_base_schema: SchemaBranch, caplog: pytest.LogCaptureFixture
) -> None:
    apply = build_apply(
        schema=equivalence_base_schema, setup=ApplySetup(update_error=MigrationError(message=MIGRATION_FAILURE))
    )
    apply.executor.released.set()

    with (
        caplog.at_level(logging.ERROR, logger="infrahub"),
        pytest.raises(MigrationError, match=f"^{MIGRATION_FAILURE}$"),
    ):
        await apply.run()

    assert apply.recorded() == [ApplyFailCall(application_id=APPLICATION_ID, error=MIGRATION_FAILURE, user_id=USER_ID)]
    assert len(apply.executor_calls) == 1
    assert apply.announcer.announcements == []
    (failure,) = find_logged_events(
        caplog, event="The apply of a staged schema change failed", schema_change_id=SCHEMA_CHANGE_ID
    )
    assert failure["exc_info"]
    await assert_every_lock_released(apply)


async def test_update_whose_rollback_does_not_complete_leaves_the_branch_apply_failed_and_records_no_failure(
    equivalence_base_schema: SchemaBranch, caplog: pytest.LogCaptureFixture
) -> None:
    rollback_error = SchemaUpdateRollbackError(branch_name=BRANCH_NAME, error=MIGRATION_FAILURE)
    apply = build_apply(schema=equivalence_base_schema, setup=ApplySetup(update_error=rollback_error))
    apply.executor.released.set()

    with caplog.at_level(logging.ERROR, logger="infrahub"), pytest.raises(SchemaUpdateRollbackError):
        await apply.run()

    assert apply.recorded() == []
    assert apply.branch_status.changes == [
        BranchStatusChange(branch=BRANCH_NAME, status=BranchStatus.APPLYING),
        BranchStatusChange(branch=BRANCH_NAME, status=BranchStatus.APPLY_FAILED),
    ]
    assert apply.journal[-2:] == [APPLY_RESOLVE_VERSION, MARK_APPLY_FAILED]
    assert apply.announcer.announcements == []
    (failure,) = find_logged_events(
        caplog,
        event="The rollback of a failed apply of a staged schema change did not complete",
        schema_change_id=SCHEMA_CHANGE_ID,
    )
    assert failure["exc_info"]
    await assert_every_lock_released(apply)


async def test_update_that_raises_reopens_the_branch_with_its_status_from_before_the_apply(
    equivalence_base_schema: SchemaBranch,
) -> None:
    apply = build_apply(
        schema=equivalence_base_schema, setup=ApplySetup(update_error=MigrationError(message=MIGRATION_FAILURE))
    )
    apply.branch.status = BranchStatus.NEED_UPGRADE_REBASE
    apply.executor.released.set()

    with pytest.raises(MigrationError):
        await apply.run()

    assert apply.branch_status.changes == [
        BranchStatusChange(branch=BRANCH_NAME, status=BranchStatus.APPLYING),
        BranchStatusChange(branch=BRANCH_NAME, status=BranchStatus.NEED_UPGRADE_REBASE),
    ]


async def test_apply_on_a_branch_left_applying_is_refused_before_it_changes_the_branch(
    equivalence_base_schema: SchemaBranch,
) -> None:
    apply = build_apply(schema=equivalence_base_schema, setup=ApplySetup())
    apply.branch.status = BranchStatus.APPLYING

    result = await apply.run()

    assert result == UnappliedStagedChange(status=StagedApplyStatus.REFUSED, error=APPLY_STOPPED_WITHOUT_LOCK)
    assert apply.journal == [READ_BRANCH]
    assert (apply.branch_status.changes, apply.recorded(), apply.executor_calls) == ([], [], [])
    await assert_every_lock_released(apply)


async def test_apply_whose_records_ended_before_the_update_fails_without_an_update_or_a_record(
    equivalence_base_schema: SchemaBranch,
) -> None:
    apply = build_apply(schema=equivalence_base_schema, setup=ApplySetup(is_update_started=False))
    apply.executor.released.set()

    result = await apply.run()

    assert apply.journal[-2:] == [APPLY_START_UPDATE, REOPEN_BRANCH]
    assert (apply.recorded(), apply.executor_calls, apply.announcer.announcements) == ([], [], [])
    assert result == UnappliedStagedChange(status=StagedApplyStatus.FAILED, error=APPLY_ENDED)
    await assert_every_lock_released(apply)


@dataclass(frozen=True)
class RecordWriteErrorCase:
    name: str
    errors: ApplyStoreErrors
    expected_recorded: list[ApplyEndCall]
    nbr_updates: int


DATABASE_ERROR_FAILURE = ApplyFailCall(application_id=APPLICATION_ID, error=DATABASE_ERROR, user_id=USER_ID)

RECORD_WRITE_ERROR_CASES: list[RecordWriteErrorCase] = [
    RecordWriteErrorCase(
        name="a_start_of_the_update",
        errors=ApplyStoreErrors(update_start=DatabaseError(message=DATABASE_ERROR)),
        expected_recorded=[DATABASE_ERROR_FAILURE],
        nbr_updates=0,
    ),
    RecordWriteErrorCase(
        name="a_completion",
        errors=ApplyStoreErrors(completion=DatabaseError(message=DATABASE_ERROR)),
        expected_recorded=[
            ApplyCompleteCall(
                application_id=APPLICATION_ID,
                version=VERSION.version,
                parent_id=VERSION.parent_id,
                applied_at=UPDATE_AT,
                user_id=USER_ID,
            ),
            DATABASE_ERROR_FAILURE,
        ],
        nbr_updates=1,
    ),
]


@pytest.mark.parametrize("case", RECORD_WRITE_ERROR_CASES, ids=lambda case: case.name)
async def test_record_write_that_raises_fails_the_apply_and_announces_nothing_for(
    equivalence_base_schema: SchemaBranch, case: RecordWriteErrorCase
) -> None:
    apply = build_apply(schema=equivalence_base_schema, setup=ApplySetup(store_errors=case.errors))
    apply.executor.released.set()

    with pytest.raises(DatabaseError, match=f"^{re.escape(DATABASE_ERROR)}$"):
        await apply.run()

    assert apply.recorded() == case.expected_recorded
    assert len([call for call in apply.executor_calls if call.method == EXECUTOR_EXECUTE]) == case.nbr_updates
    assert apply.announcer.announcements == []


async def test_failure_that_cannot_be_recorded_is_logged_and_the_error_of_the_update_is_raised(
    equivalence_base_schema: SchemaBranch, caplog: pytest.LogCaptureFixture
) -> None:
    apply = build_apply(
        schema=equivalence_base_schema,
        setup=ApplySetup(
            update_error=MigrationError(message=MIGRATION_FAILURE),
            store_errors=ApplyStoreErrors(failure=DatabaseError(message=DATABASE_ERROR)),
        ),
    )
    apply.executor.released.set()

    with (
        caplog.at_level(logging.ERROR, logger="infrahub"),
        pytest.raises(MigrationError, match=f"^{MIGRATION_FAILURE}$"),
    ):
        await apply.run()

    assert apply.recorded() == [ApplyFailCall(application_id=APPLICATION_ID, error=MIGRATION_FAILURE, user_id=USER_ID)]
    assert (
        len(
            find_logged_events(
                caplog,
                event="Could not record the failure of the apply of a staged schema change",
                schema_change_id=SCHEMA_CHANGE_ID,
            )
        )
        == 1
    )
    await assert_every_lock_released(apply)


async def test_failure_that_the_store_does_not_write_is_logged_and_the_error_of_the_update_is_raised(
    equivalence_base_schema: SchemaBranch, caplog: pytest.LogCaptureFixture
) -> None:
    apply = build_apply(
        schema=equivalence_base_schema,
        setup=ApplySetup(update_error=MigrationError(message=MIGRATION_FAILURE), is_end_recorded=False),
    )
    apply.executor.released.set()

    with (
        caplog.at_level(logging.WARNING, logger="infrahub"),
        pytest.raises(MigrationError, match=f"^{MIGRATION_FAILURE}$"),
    ):
        await apply.run()

    assert apply.recorded() == [ApplyFailCall(application_id=APPLICATION_ID, error=MIGRATION_FAILURE, user_id=USER_ID)]
    (warning,) = find_logged_events(caplog, event=UNRECORDED_END_EVENT, schema_change_id=SCHEMA_CHANGE_ID)
    assert warning["status"] == StagedApplyStatus.FAILED.value
    await assert_every_lock_released(apply)


@dataclass(frozen=True)
class UnrecordedEndCase:
    name: str
    outcome: StagedImpactOutcome
    expected_status: StagedApplyStatus


UNRECORDED_END_CASES: list[UnrecordedEndCase] = [
    UnrecordedEndCase(
        name="a_refusal",
        outcome=StagedImpactOutcome(is_stored=True, validations=(PART_NUMBER_FAILED,)),
        expected_status=StagedApplyStatus.REFUSED,
    ),
    UnrecordedEndCase(
        name="a_failed_calculation",
        outcome=StagedImpactOutcome(is_stored=True, error=CALCULATION_ERROR),
        expected_status=StagedApplyStatus.FAILED,
    ),
]


@pytest.mark.parametrize("case", UNRECORDED_END_CASES, ids=lambda case: case.name)
async def test_end_before_the_update_that_the_store_does_not_write_is_logged_and_returned_for(
    equivalence_base_schema: SchemaBranch, caplog: pytest.LogCaptureFixture, case: UnrecordedEndCase
) -> None:
    apply = build_apply(schema=equivalence_base_schema, setup=ApplySetup(outcome=case.outcome, is_end_recorded=False))

    with caplog.at_level(logging.WARNING, logger="infrahub"):
        result = await apply.run()

    assert isinstance(result, UnappliedStagedChange)
    assert result.status == case.expected_status
    (warning,) = find_logged_events(caplog, event=UNRECORDED_END_EVENT, schema_change_id=SCHEMA_CHANGE_ID)
    assert warning["status"] == case.expected_status.value
    assert apply.executor_calls == []
    await assert_every_lock_released(apply)


async def test_completion_that_the_store_does_not_write_raises_record_not_found_and_announces_nothing(
    equivalence_base_schema: SchemaBranch,
) -> None:
    apply = build_apply(schema=equivalence_base_schema, setup=ApplySetup(is_end_recorded=False))
    apply.executor.released.set()

    with pytest.raises(SchemaChangeRecordNotFoundError) as raised:
        await apply.run()

    assert raised.value.schema_change_id == SCHEMA_CHANGE_ID
    assert apply.recorded() == [
        ApplyCompleteCall(
            application_id=APPLICATION_ID,
            version=VERSION.version,
            parent_id=VERSION.parent_id,
            applied_at=UPDATE_AT,
            user_id=USER_ID,
        ),
        ApplyFailCall(application_id=APPLICATION_ID, error=raised.value.message, user_id=USER_ID),
    ]
    assert apply.announcer.announcements == []
    await assert_every_lock_released(apply)


@dataclass(frozen=True)
class FailedBeforeUpdateCase:
    name: str
    setup: ApplySetup
    expected_error: str


FAILED_BEFORE_UPDATE_CASES: list[FailedBeforeUpdateCase] = [
    FailedBeforeUpdateCase(
        name="a_calculation_that_failed",
        setup=ApplySetup(outcome=StagedImpactOutcome(is_stored=True, error=CALCULATION_ERROR)),
        expected_error=CALCULATION_ERROR,
    ),
    FailedBeforeUpdateCase(
        name="an_impact_that_the_calculation_could_not_store",
        setup=ApplySetup(outcome=StagedImpactOutcome(is_stored=False)),
        expected_error=NOT_CALCULATED,
    ),
    FailedBeforeUpdateCase(
        name="a_staged_change_whose_impact_cannot_be_replaced",
        setup=ApplySetup(is_impact_stored=False),
        expected_error=NOT_CALCULATED,
    ),
]


@pytest.mark.parametrize("case", FAILED_BEFORE_UPDATE_CASES, ids=lambda case: case.name)
async def test_apply_is_recorded_as_failed_and_nothing_is_updated_for(
    equivalence_base_schema: SchemaBranch, case: FailedBeforeUpdateCase
) -> None:
    apply = build_apply(schema=equivalence_base_schema, setup=case.setup)

    result = await apply.run()

    assert apply.recorded() == [
        ApplyFailCall(application_id=APPLICATION_ID, error=case.expected_error, user_id=USER_ID)
    ]
    assert (apply.executor_calls, apply.announcer.announcements) == ([], [])
    assert result == UnappliedStagedChange(status=StagedApplyStatus.FAILED, error=case.expected_error)
    await assert_every_lock_released(apply)


@dataclass(frozen=True)
class RaisedBeforeUpdateCase:
    name: str
    setup: ApplySetup


RAISED_BEFORE_UPDATE_CASES: list[RaisedBeforeUpdateCase] = [
    RaisedBeforeUpdateCase(
        name="a_calculation_that_raises",
        setup=ApplySetup(calculation_error=DatabaseError(message=DATABASE_ERROR)),
    ),
    RaisedBeforeUpdateCase(
        name="an_impact_that_cannot_be_replaced",
        setup=ApplySetup(impact_replacement_error=DatabaseError(message=DATABASE_ERROR)),
    ),
]


@pytest.mark.parametrize("case", RAISED_BEFORE_UPDATE_CASES, ids=lambda case: case.name)
async def test_apply_is_recorded_as_failed_nothing_is_updated_and_the_error_is_raised_for(
    equivalence_base_schema: SchemaBranch, case: RaisedBeforeUpdateCase
) -> None:
    apply = build_apply(schema=equivalence_base_schema, setup=case.setup)

    with pytest.raises(DatabaseError, match=f"^{re.escape(DATABASE_ERROR)}$"):
        await apply.run()

    assert apply.recorded() == [DATABASE_ERROR_FAILURE]
    assert (apply.executor_calls, apply.announcer.announcements) == ([], [])
    await assert_every_lock_released(apply)


@dataclass(frozen=True)
class RefusedBeforeStartCase:
    name: str
    setup: ApplySetup
    expected_error: str
    expected_journal: list[str]


REFUSED_BEFORE_START_CASES: list[RefusedBeforeStartCase] = [
    RefusedBeforeStartCase(
        name="a_branch_with_no_staged_change",
        setup=ApplySetup(operations=None),
        expected_error=NO_STAGED_CHANGE,
        expected_journal=[],
    ),
    RefusedBeforeStartCase(
        name="a_staged_change_replaced_before_the_locks",
        setup=ApplySetup(requested_schema_change_id=REPLACING_SCHEMA_CHANGE_ID),
        expected_error=NOT_STAGED_CHANGE,
        expected_journal=[],
    ),
    RefusedBeforeStartCase(
        name="a_staged_change_replaced_while_the_apply_waited_for_the_locks",
        setup=ApplySetup(
            staged_under_lock=build_staged(operations=(ADD_SERIAL,), schema_change_id=REPLACING_SCHEMA_CHANGE_ID)
        ),
        expected_error=REPLACED_CHANGE,
        expected_journal=[READ_BRANCH, CHECK_BRANCH_STATUS, READ_SCHEMA],
    ),
    RefusedBeforeStartCase(
        name="a_branch_status_that_blocks",
        setup=ApplySetup(status_error=BranchNeedsRebaseError(identifier=BRANCH_NAME, message=REBASE_ERROR)),
        expected_error=REBASE_ERROR,
        expected_journal=[READ_BRANCH, CHECK_BRANCH_STATUS],
    ),
    RefusedBeforeStartCase(
        name="an_apply_that_runs",
        setup=ApplySetup(running_apply_started_at=NOW),
        expected_error=APPLY_RUNNING,
        expected_journal=[],
    ),
    RefusedBeforeStartCase(
        name="an_apply_that_stopped_and_whose_lock_no_worker_holds",
        setup=ApplySetup(running_apply_started_at=Timestamp(STAGED_AT)),
        expected_error=APPLY_STOPPED_WITHOUT_LOCK,
        expected_journal=[],
    ),
    RefusedBeforeStartCase(
        name="an_apply_left_running_that_is_found_under_the_locks",
        setup=ApplySetup(
            staged_under_lock=build_staged(operations=(ADD_SERIAL, REQUIRE_PART_NUMBER), running_apply_started_at=NOW)
        ),
        expected_error=APPLY_LEFT_RUNNING,
        expected_journal=[READ_BRANCH, CHECK_BRANCH_STATUS, READ_SCHEMA],
    ),
    RefusedBeforeStartCase(
        name="a_staged_change_that_is_gone_when_the_apply_starts",
        setup=ApplySetup(is_apply_started=False),
        expected_error=NO_STAGED_CHANGE,
        expected_journal=[READ_BRANCH, CHECK_BRANCH_STATUS, READ_SCHEMA, MARK_APPLYING, APPLY_START, REOPEN_BRANCH],
    ),
]


@pytest.mark.parametrize("case", REFUSED_BEFORE_START_CASES, ids=lambda case: case.name)
async def test_apply_is_refused_and_records_and_updates_nothing_for(
    equivalence_base_schema: SchemaBranch, case: RefusedBeforeStartCase
) -> None:
    apply = build_apply(schema=equivalence_base_schema, setup=case.setup)

    result = await apply.run()

    assert apply.journal == case.expected_journal
    assert (apply.recorded(), apply.executor_calls, apply.announcer.announcements) == ([], [], [])
    assert result == UnappliedStagedChange(status=StagedApplyStatus.REFUSED, error=case.expected_error)
    await assert_every_lock_released(apply)


async def test_apply_waits_for_the_apply_lock_of_its_branch(equivalence_base_schema: SchemaBranch) -> None:
    apply = build_apply(schema=equivalence_base_schema, setup=ApplySetup())
    apply.executor.released.set()
    impact_lock = apply.lock_registry.get(
        name=BRANCH_NAME, namespace=SCHEMA_CHANGE_STAGED_IMPACT_LOCK_NAMESPACE, ttl=LOCK_TTL_SECONDS, renew=True
    )
    lock = apply.lock_registry.get(name=BRANCH_NAME, namespace=SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE)

    async with lock:
        # A task that copies the context of the holder would enter the lock again without waiting.
        running = asyncio.create_task(apply.run(), context=contextvars.Context())
        await wait_for_the_locks(apply)
        while_locked = (list(apply.journal), await impact_lock.locked())
    result = await asyncio.wait_for(running, timeout=WAIT_TIMEOUT_SECONDS)

    assert while_locked == ([], True)
    assert isinstance(result, AppliedStagedChange)


async def test_apply_waits_for_the_schema_lock_while_it_holds_the_impact_and_apply_locks(
    equivalence_base_schema: SchemaBranch,
) -> None:
    apply = build_apply(schema=equivalence_base_schema, setup=ApplySetup())
    apply.executor.released.set()
    impact_lock = apply.lock_registry.get(
        name=BRANCH_NAME, namespace=SCHEMA_CHANGE_STAGED_IMPACT_LOCK_NAMESPACE, ttl=LOCK_TTL_SECONDS, renew=True
    )
    apply_lock = apply.lock_registry.get(name=BRANCH_NAME, namespace=SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE)

    async with apply.lock_registry.global_schema_lock():
        running = asyncio.create_task(apply.run(), context=contextvars.Context())
        await wait_for_the_locks(apply)
        while_locked = (list(apply.journal), await impact_lock.locked(), await apply_lock.locked())
    result = await asyncio.wait_for(running, timeout=WAIT_TIMEOUT_SECONDS)

    assert while_locked == ([], True, True)
    assert isinstance(result, AppliedStagedChange)


def build_calculator(
    *, schema: SchemaBranch, impacts: RecordingImpactStore, lock_registry: InfrahubLockRegistry, is_gated: bool
) -> tuple[StagedImpactCalculator, LockingBranchSchemaReader]:
    """Return a calculator of the impact of the staged schema change, whose schema reader takes the schema lock."""
    branch = build_branch()
    schema_reader = LockingBranchSchemaReader(
        states={
            BRANCH_NAME: BranchSchemaState(branch=branch, schema=schema, schema_hash=BRANCH_SCHEMA_HASH),
            DEFAULT_BRANCH_NAME: BranchSchemaState(
                branch=Branch(name=DEFAULT_BRANCH_NAME, is_default=True), schema=schema, schema_hash=BRANCH_SCHEMA_HASH
            ),
        },
        lock_registry=lock_registry,
        is_gated=is_gated,
    )
    calculator = StagedImpactCalculator(
        impacts=impacts,
        schema_changes=SequencedStagedSchemaChangeReader(
            sequence=[build_staged(operations=(ADD_SERIAL, REQUIRE_PART_NUMBER))]
        ),
        schema_reader=schema_reader,
        operation_checker=build_staged_operation_checker(),
        planner=build_schema_replay_planner(),
        impact_builder=SchemaChangeImpactBuilder(
            dependency_detector=MigrationCountDependencyDetector(),
            validation_runner=RecordingStepValidator(outcomes=(PART_NUMBER_PASSED,)),
            migration_counter=RecordingMigrationCounter(),
        ),
        lock_registry=lock_registry,
        lock_ttl_seconds=LOCK_TTL_SECONDS,
        default_branch_name=DEFAULT_BRANCH_NAME,
    )
    return calculator, schema_reader


async def test_apply_and_a_calculation_of_the_impact_of_its_branch_that_runs_beside_it_both_finish(
    equivalence_base_schema: SchemaBranch,
) -> None:
    lock_registry = InfrahubLockRegistry(local_only=True)
    background_impacts = RecordingImpactStore(
        impact=build_running_staged_impact(branch=BRANCH_NAME, at=Timestamp(STAGED_AT), user_id=USER_ID), journal=[]
    )
    background, background_reader = build_calculator(
        schema=equivalence_base_schema, impacts=background_impacts, lock_registry=lock_registry, is_gated=True
    )
    apply_impacts = RecordingImpactStore(
        impact=build_running_staged_impact(branch=BRANCH_NAME, at=Timestamp(STAGED_AT), user_id=USER_ID), journal=[]
    )
    apply_calculator, _ = build_calculator(
        schema=equivalence_base_schema, impacts=apply_impacts, lock_registry=lock_registry, is_gated=False
    )
    executor = GatedSchemaUpdateExecutor(calls=[], updated_hash=UPDATED_HASH)
    executor.released.set()
    branch = build_branch()
    staged_reader = SequencedStagedSchemaChangeReader(
        sequence=[build_staged(operations=(ADD_SERIAL, REQUIRE_PART_NUMBER))]
    )
    applier = StagedSchemaChangeApplier(
        admission=StagedApplyAdmission(
            gate=build_gate(schema_changes=staged_reader, lock_registry=lock_registry),
            branch_reader=FixedBranchReader(branches=[branch], journal=[]),
            status_checker=FixedBranchWriteChecker(journal=[]),
            schema_reader=FixedBranchSchemaReader(
                states={
                    BRANCH_NAME: BranchSchemaState(
                        branch=branch, schema=equivalence_base_schema, schema_hash=BRANCH_SCHEMA_HASH
                    )
                },
                journal=[],
            ),
        ),
        locks=StagedApplyLocks(lock_registry=lock_registry, impact_lock_ttl_seconds=LOCK_TTL_SECONDS),
        planner=StagedApplyPlanner(impacts=apply_impacts, calculator=apply_calculator),
        store=RecordingStagedApplyStore(started=STARTED, journal=[]),
        version_resolver=build_version_resolver(journal=[]),
        update_executor=executor,
        announcer=RecordingStagedApplyAnnouncer(journal=[]),
        branch_status=RecordingStagedApplyBranchStatusWriter(journal=[]),
        clock=SteppingClock(start=STARTED_AT, step_seconds=CLOCK_STEP_SECONDS),
    )
    context = InfrahubContext.init(
        branch=branch, account=AccountSession(auth_type=AuthType.JWT, authenticated=True, account_id=USER_ID)
    )
    background_impact = background_impacts.impact
    assert background_impact is not None

    # Each task starts from an empty context, as a flow on another task does, so neither enters a lock of the other.
    calculating = asyncio.create_task(
        background.calculate(branch_name=BRANCH_NAME, impact_id=background_impact.uuid, task_id=BACKGROUND_TASK_ID),
        context=contextvars.Context(),
    )
    await asyncio.wait_for(background_reader.started.wait(), timeout=WAIT_TIMEOUT_SECONDS)
    applying = asyncio.create_task(
        applier.apply(
            branch_name=BRANCH_NAME,
            schema_change_id=SCHEMA_CHANGE_ID,
            user_id=USER_ID,
            migrations_run=WorkflowMigrations(context=context),
            task_id=TASK_ID,
        ),
        context=contextvars.Context(),
    )
    # Nothing between the read of the staged change and the locks suspends the apply, so it then waits for a lock.
    await asyncio.wait_for(staged_reader.read.wait(), timeout=WAIT_TIMEOUT_SECONDS)
    background_reader.released.set()

    async with asyncio.timeout(WAIT_TIMEOUT_SECONDS):
        outcome = await calculating
        result = await applying

    assert outcome.is_stored is True
    assert result == AppliedStagedChange(version=VERSION.version, schema_hash=UPDATED_HASH)
    assert (len(background_impacts.completions), len(apply_impacts.completions)) == (1, 1)


async def test_apply_cancelled_during_the_update_is_completed_and_announced_then_raises_the_cancellation(
    equivalence_base_schema: SchemaBranch,
) -> None:
    apply = build_apply(schema=equivalence_base_schema, setup=ApplySetup())
    running = asyncio.create_task(apply.run())
    await asyncio.wait_for(apply.executor.started.wait(), timeout=WAIT_TIMEOUT_SECONDS)
    running.cancel()
    await asyncio.sleep(0)
    apply.executor.released.set()

    with pytest.raises(asyncio.CancelledError, match=r"^$"):
        await asyncio.wait_for(running, timeout=WAIT_TIMEOUT_SECONDS)

    assert apply.step is not None
    assert apply.step.candidate is not None
    assert apply.recorded() == [
        ApplyCompleteCall(
            application_id=APPLICATION_ID,
            version=VERSION.version,
            parent_id=VERSION.parent_id,
            applied_at=UPDATE_AT,
            user_id=USER_ID,
        )
    ]
    assert apply.announcer.announcements == [
        AppliedAnnouncement(
            branch=apply.branch,
            schema_change_id=SCHEMA_CHANGE_ID,
            version=VERSION.version,
            diff=apply.step.candidate.validation.diff,
            context=apply.context,
        )
    ]
    await assert_every_lock_released(apply)


async def test_apply_cancelled_during_an_update_that_fails_is_recorded_as_failed_and_logs_the_error(
    equivalence_base_schema: SchemaBranch, caplog: pytest.LogCaptureFixture
) -> None:
    apply = build_apply(
        schema=equivalence_base_schema, setup=ApplySetup(update_error=MigrationError(message=MIGRATION_FAILURE))
    )

    with caplog.at_level(logging.ERROR, logger="infrahub"):
        running = asyncio.create_task(apply.run())
        await asyncio.wait_for(apply.executor.started.wait(), timeout=WAIT_TIMEOUT_SECONDS)
        running.cancel()
        await asyncio.sleep(0)
        apply.executor.released.set()
        with pytest.raises(asyncio.CancelledError, match=r"^$"):
            await asyncio.wait_for(running, timeout=WAIT_TIMEOUT_SECONDS)

    assert apply.recorded() == [ApplyFailCall(application_id=APPLICATION_ID, error=MIGRATION_FAILURE, user_id=USER_ID)]
    assert apply.announcer.announcements == []
    (failure,) = find_logged_events(caplog, event=CANCELLED_APPLY_FAILURE_EVENT, schema_change_id=SCHEMA_CHANGE_ID)
    assert failure["exc_info"]
    await assert_every_lock_released(apply)


async def test_apply_cancelled_during_the_calculation_is_recorded_as_failed_and_updates_nothing(
    equivalence_base_schema: SchemaBranch,
) -> None:
    apply = build_apply(schema=equivalence_base_schema, setup=ApplySetup(is_calculation_gated=True))
    running = asyncio.create_task(apply.run())
    await asyncio.wait_for(apply.calculator.started.wait(), timeout=WAIT_TIMEOUT_SECONDS)
    running.cancel()

    with pytest.raises(asyncio.CancelledError, match=r"^$"):
        await asyncio.wait_for(running, timeout=WAIT_TIMEOUT_SECONDS)

    assert apply.recorded() == [ApplyFailCall(application_id=APPLICATION_ID, error=APPLY_CANCELLED, user_id=USER_ID)]
    assert (apply.executor_calls, apply.announcer.announcements) == ([], [])
    await assert_every_lock_released(apply)


async def test_apply_cancelled_while_its_start_is_written_is_recorded_as_failed_and_calculates_nothing(
    equivalence_base_schema: SchemaBranch,
) -> None:
    apply = build_apply(schema=equivalence_base_schema, setup=ApplySetup(is_start_gated=True))
    running = asyncio.create_task(apply.run())
    await asyncio.wait_for(apply.store.start_entered.wait(), timeout=WAIT_TIMEOUT_SECONDS)
    running.cancel()
    await asyncio.sleep(0)
    apply.store.start_released.set()

    with pytest.raises(asyncio.CancelledError, match=r"^$"):
        await asyncio.wait_for(running, timeout=WAIT_TIMEOUT_SECONDS)

    assert apply.recorded() == [ApplyFailCall(application_id=APPLICATION_ID, error=APPLY_CANCELLED, user_id=USER_ID)]
    assert (apply.calculator.calls, apply.executor_calls) == ([], [])
    await assert_every_lock_released(apply)
