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
from infrahub.core.constants import SchemaPathType
from infrahub.core.models import SchemaBranchHash
from infrahub.core.path import SchemaPath
from infrahub.core.schema.update_coordinator import WorkflowMigrations
from infrahub.core.schema_change.constants import SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE
from infrahub.core.schema_change.enums import (
    SchemaChangeInvalidOperationReason,
    SchemaChangeSource,
    SchemaChangeStatus,
    SchemaChangeStepDirection,
    SchemaChangeValidationResult,
    SchemaOperationSection,
)
from infrahub.core.schema_change.factory import build_schema_replay_planner
from infrahub.core.schema_change.impact_repository import build_running_staged_impact
from infrahub.core.schema_change.models import SchemaChange, StagedOperationProblem
from infrahub.core.schema_change.replay.conflict_resolutions import SchemaConflictResolutions
from infrahub.core.schema_change.replay.planner import StoredSchemaChange
from infrahub.core.schema_change.replay.validation_runner import ValidationOutcome
from infrahub.core.schema_change.repository import StagedSchemaChangeState, StartedApply
from infrahub.core.schema_change.staging.applier import (
    StagedApplyResult,
    StagedApplyStatus,
    StagedSchemaChangeApplier,
)
from infrahub.core.schema_change.staging.apply_state import StagedApplyStateReader
from infrahub.core.schema_change.staging.branch_schema_reader import BranchSchemaState
from infrahub.core.schema_change.staging.calculator import StagedImpactOutcome
from infrahub.core.timestamp import Timestamp
from infrahub.events.schema_change_action import SchemaChangeAppliedEvent
from infrahub.exceptions import BranchNeedsRebaseError, DatabaseError, MigrationError
from infrahub.lock import GLOBAL_SCHEMA_LOCK, InfrahubLockRegistry
from tests.adapters.cache import MemoryCache
from tests.adapters.event import MemoryInfrahubEvent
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
    APPLY_COMPLETE,
    APPLY_FAIL,
    APPLY_REFUSE,
    APPLY_START,
    CALCULATE_IMPACT,
    CHECK_BRANCH_STATUS,
    NOTIFY_SCHEMA_UPDATE,
    READ_BRANCH,
    READ_SCHEMA,
    REPLACE_IMPACT,
    ApplyRecorderErrors,
    FixedBranchReader,
    FixedBranchSchemaReader,
    FixedBranchWriteChecker,
    FixedImpactCalculator,
    FixedStagedSchemaChangeReader,
    ImpactCalculationCall,
    ImpactStoreErrors,
    RecordingImpactStore,
    RecordingSchemaUpdateAnnouncer,
    RecordingStagedApplyRecorder,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.models import SchemaChangeImpact
    from infrahub.core.schema_change.operations import SchemaOperation
    from infrahub.core.schema_change.replay.planner import PlannedStep

ATTRIBUTES = SchemaOperationSection.ATTRIBUTES
BRANCH_NAME = "device-serials"
BRANCH_UUID = UUID("3b1f0c52-9d2e-4c61-8a47-5e0d9b7c1a20")
BRANCHED_FROM = "2026-03-01T08:00:00.000000Z"
SCHEMA_CHANGED_AT = "2026-03-01T12:00:00.000000Z"
STAGED_AT = "2026-03-02T09:00:00.000000Z"
USER_ID = "a1b2c3d4-0000-4000-8000-000000000001"
SCHEMA_CHANGE_ID = "18a2cd60-2222-4a6b-9c3d-2e4f6a8b0c1d"
APPLICATION_ID = "7d4e2a91-4444-4c1b-b5d6-9a8f7e6d5c4b"
STEP_ID = "2c9b8e7f-5555-4d3a-a1b2-0f1e2d3c4b5a"
TASK_ID = "0d9f6c1e-3333-4b7a-8e21-6f5a4c3b2a10"
ACTIVE_WORKER_ID = "task-worker-1"
BRANCH_SCHEMA_HASH = "8f2b6d0c41a9e7355be1c0d47a96f213"
UPDATED_HASH = "c41d7e90a2b3f568"
VERSION = 4
GRACE_PERIOD_SECONDS = 60
NBR_EVENT_LOOP_TURNS = 10
OPTIONAL_UPDATE = "attribute.optional.update"
MIGRATION_FAILURE = "The migration node.attribute.add failed on 2 nodes"
DATABASE_ERROR = "Unable to connect to the database at bolt://database:7687"
CALCULATION_ERROR = "The calculation failed while running the validations. The log of its task holds the details."
REBASE_ERROR = f"Branch {BRANCH_NAME} must be rebased before any updates can be made"
NO_STAGED_CHANGE = f"No schema change is staged on branch '{BRANCH_NAME}'."
APPLY_RUNNING = f"An apply of the schema change staged on branch '{BRANCH_NAME}' is running."
APPLY_STOPPED_WITHOUT_LOCK = (
    f"An apply of the schema change staged on branch '{BRANCH_NAME}' stopped before it ended, "
    f"and its lock is absent. Run 'infrahub recover apply {BRANCH_NAME} --force' to roll it back."
)
APPLY_CANCELLED = "The apply was cancelled before it changed the schema of the branch."
FAILING_VALIDATIONS_ADVICE = "Fix the nodes that fail these validations, and apply again."
STAGE_AGAIN_ADVICE = "Stage the schema change again."
CANCELLED_APPLY_FAILURE_EVENT = "The apply of a staged schema change failed after it was cancelled"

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
    operations: Sequence[SchemaOperation], running_apply_started_at: Timestamp | None = None
) -> StagedSchemaChangeState:
    return StagedSchemaChangeState(
        schema_change=SchemaChange(
            uuid=SCHEMA_CHANGE_ID,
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


@dataclass(frozen=True)
class ApplySetup:
    """What an apply finds stored, and what its collaborators return or raise."""

    operations: Sequence[SchemaOperation] | None = (ADD_SERIAL, REQUIRE_PART_NUMBER)
    """The operations of the schema change staged on the branch; none when the branch has none staged."""

    running_apply_started_at: Timestamp | None = None
    outcome: StagedImpactOutcome | None = None
    """What the calculation returns; none for the planned step of the operations with validations that passed."""

    is_calculation_gated: bool = False
    calculation_error: Exception | None = None
    status_error: Exception | None = None
    is_apply_started: bool = True
    is_impact_stored: bool = True
    impact_replacement_error: Exception | None = None
    update_error: Exception | None = None
    recorder_errors: ApplyRecorderErrors | None = None


@dataclass
class Apply:
    """An applier of the schema change staged on a branch, with the doubles that it reads and writes."""

    applier: StagedSchemaChangeApplier
    branch: Branch
    impact: SchemaChangeImpact
    step: PlannedStep | None
    journal: list[str]
    calculator: FixedImpactCalculator
    recorder: RecordingStagedApplyRecorder
    executor: GatedSchemaUpdateExecutor
    executor_calls: list[SchemaApplicationCall]
    announcer: RecordingSchemaUpdateAnnouncer
    events: MemoryInfrahubEvent
    lock_registry: InfrahubLockRegistry
    context: InfrahubContext

    async def run(self) -> StagedApplyResult:
        return await self.applier.apply(
            branch_name=BRANCH_NAME,
            user_id=USER_ID,
            migrations_run=WorkflowMigrations(context=self.context),
            task_id=TASK_ID,
        )

    def recorded(self) -> list[tuple[str, object]]:
        """Return each call that ended the apply, with its text, its error or its `applied_at`."""
        ends = {APPLY_REFUSE: "text", APPLY_FAIL: "error", APPLY_COMPLETE: "applied_at"}
        return [(call.method, call.arguments[ends[call.method]]) for call in self.recorder.calls if call.method in ends]


def build_apply(*, schema: SchemaBranch, setup: ApplySetup) -> Apply:
    journal: list[str] = []
    branch = Branch(
        name=BRANCH_NAME,
        uuid=BRANCH_UUID,
        branched_from=BRANCHED_FROM,
        schema_changed_at=SCHEMA_CHANGED_AT,
        schema_hash=SchemaBranchHash(main=UPDATED_HASH),
    )
    impact = build_running_staged_impact(branch=BRANCH_NAME, at=Timestamp(STAGED_AT), user_id=USER_ID)
    step = None if setup.operations is None else plan_step(schema=schema, operations=setup.operations)
    outcome = setup.outcome
    if outcome is None:
        outcome = StagedImpactOutcome(is_stored=True, validations=(PART_NUMBER_PASSED,), step=step)
    calculator = FixedImpactCalculator(
        outcome=outcome, journal=journal, error=setup.calculation_error, is_gated=setup.is_calculation_gated
    )
    recorder = RecordingStagedApplyRecorder(
        started=STARTED if setup.is_apply_started else None,
        version=VERSION,
        journal=journal,
        errors=setup.recorder_errors,
    )
    executor_calls: list[SchemaApplicationCall] = []
    executor = GatedSchemaUpdateExecutor(calls=executor_calls, updated_hash=UPDATED_HASH, error=setup.update_error)
    announcer = RecordingSchemaUpdateAnnouncer(journal=journal)
    events = MemoryInfrahubEvent()
    lock_registry = InfrahubLockRegistry(local_only=True)
    context = InfrahubContext.init(
        branch=branch, account=AccountSession(auth_type=AuthType.JWT, authenticated=True, account_id=USER_ID)
    )
    applier = StagedSchemaChangeApplier(
        schema_changes=FixedStagedSchemaChangeReader(
            staged={}
            if setup.operations is None
            else {
                BRANCH_NAME: build_staged(
                    operations=setup.operations, running_apply_started_at=setup.running_apply_started_at
                )
            }
        ),
        apply_state_reader=StagedApplyStateReader(
            cache=MemoryCache(),
            worker_liveness=StaticWorkerLiveness(active_worker_ids={ACTIVE_WORKER_ID}),
            grace_period_seconds=GRACE_PERIOD_SECONDS,
        ),
        branch_reader=FixedBranchReader(branches=[branch], journal=journal),
        status_checker=FixedBranchWriteChecker(journal=journal, error=setup.status_error),
        schema_reader=FixedBranchSchemaReader(
            states={BRANCH_NAME: BranchSchemaState(schema=schema, schema_hash=BRANCH_SCHEMA_HASH)}, journal=journal
        ),
        impacts=RecordingImpactStore(
            impact=impact if setup.is_impact_stored else None,
            journal=journal,
            errors=ImpactStoreErrors(replacement=setup.impact_replacement_error),
        ),
        calculator=calculator,
        recorder=recorder,
        update_executor=executor,
        after_update=announcer,
        event_service=events,
        lock_registry=lock_registry,
    )
    return Apply(
        applier=applier,
        branch=branch,
        impact=impact,
        step=step,
        journal=journal,
        calculator=calculator,
        recorder=recorder,
        executor=executor,
        executor_calls=executor_calls,
        announcer=announcer,
        events=events,
        lock_registry=lock_registry,
        context=context,
    )


async def assert_both_locks_released(apply: Apply) -> None:
    apply_lock = apply.lock_registry.get(name=BRANCH_NAME, namespace=SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE)
    schema_lock = apply.lock_registry.get(name=GLOBAL_SCHEMA_LOCK)
    assert (await apply_lock.locked(), await schema_lock.locked()) == (False, False)


async def test_valid_change_is_started_calculated_updated_and_completed_then_announced(
    equivalence_base_schema: SchemaBranch,
) -> None:
    apply = build_apply(schema=equivalence_base_schema, setup=ApplySetup())
    apply.executor.released.set()
    started_at = Timestamp()

    result = await apply.run()

    assert apply.step is not None
    assert apply.step.candidate is not None
    assert apply.journal == [
        READ_BRANCH,
        CHECK_BRANCH_STATUS,
        READ_SCHEMA,
        APPLY_START,
        REPLACE_IMPACT,
        CALCULATE_IMPACT,
        APPLY_COMPLETE,
        NOTIFY_SCHEMA_UPDATE,
    ]
    start = apply.recorder.calls[0].arguments
    apply_at = start["at"]
    assert isinstance(apply_at, Timestamp)
    assert started_at <= apply_at <= Timestamp()
    assert start == {
        "schema_change_id": SCHEMA_CHANGE_ID,
        "branch": BRANCH_NAME,
        "at": apply_at,
        "branch_schema_changed_at": Timestamp(SCHEMA_CHANGED_AT),
        "user_id": USER_ID,
    }
    assert apply.calculator.calls == [
        ImpactCalculationCall(branch_name=BRANCH_NAME, impact_id=apply.impact.uuid, task_id=TASK_ID)
    ]
    (execution,) = [call.arguments for call in apply.executor_calls if call.method == EXECUTOR_EXECUTE]
    assert execution == {
        "branch": apply.branch,
        "origin_schema": apply.step.origin_schema,
        "rollback_schema": apply.step.origin_schema,
        "candidate_schema": apply.step.candidate.schema,
        "at": apply_at,
        "context": apply.context,
        "diff": apply.step.candidate.validation.diff,
        "migrations": apply.step.candidate.validation.migrations,
        "limit": [TestKind.DEVICE],
        "user_id": USER_ID,
        "step_id": STEP_ID,
    }
    assert apply.recorded() == [(APPLY_COMPLETE, apply_at)]
    assert apply.recorder.calls[-1].arguments == {
        "started": STARTED,
        "branch": apply.branch,
        "applied_at": apply_at,
        "user_id": USER_ID,
    }
    assert result == StagedApplyResult(
        status=StagedApplyStatus.APPLIED, schema_change_id=SCHEMA_CHANGE_ID, version=VERSION, schema_hash=UPDATED_HASH
    )
    await assert_both_locks_released(apply)


async def test_applied_event_is_sent_as_the_parent_of_the_schema_update_that_the_notifier_receives(
    equivalence_base_schema: SchemaBranch,
) -> None:
    apply = build_apply(schema=equivalence_base_schema, setup=ApplySetup())
    apply.executor.released.set()

    await apply.run()

    assert apply.step is not None
    assert apply.step.candidate is not None
    (event,) = apply.events.events
    assert isinstance(event, SchemaChangeAppliedEvent)
    assert event.get_payload() == {
        "branch_name": BRANCH_NAME,
        "schema_change_id": SCHEMA_CHANGE_ID,
        "version": VERSION,
        "schema_hash": UPDATED_HASH,
    }
    assert (event.meta.context.account_id, event.meta.context.branch.name, event.meta.has_children) == (
        USER_ID,
        BRANCH_NAME,
        True,
    )
    (notification,) = apply.announcer.notifications
    assert (notification.branch, notification.diff) == (apply.branch, apply.step.candidate.validation.diff)
    assert (notification.meta.parent, notification.meta.level, notification.meta.context.account_id) == (
        event.meta.id,
        1,
        USER_ID,
    )
    assert [(ancestor.id, ancestor.name) for ancestor in notification.meta.ancestors] == [
        (event.get_id(), "infrahub.schema_change.applied")
    ]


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
            ),
        ),
        expected_text=(
            "Operation 1 of the staged schema change no longer fits the schema of the branch: element_exists.\n"
            "Operation 2 of the staged schema change no longer fits the schema of the branch: element_removed.\n"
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
            "The validation attribute.optional.update of the attribute 'serial' of 'TestingDevice' failed for 1 node. "
            "Cause: the added attribute 'serial' of 'TestingDevice'.\n"
            "The validation attribute.optional.update of the attribute 'part_number' of 'TestingDevice' failed for "
            "12 nodes. Cause: the change of 'optional' on the attribute 'part_number' of 'TestingDevice'.\n"
            f"{FAILING_VALIDATIONS_ADVICE}"
        ),
    ),
]


@pytest.mark.parametrize("case", REFUSED_BY_IMPACT_CASES, ids=lambda case: case.name)
async def test_apply_is_refused_through_the_recorder_and_nothing_is_updated_for(
    equivalence_base_schema: SchemaBranch, case: RefusedByImpactCase
) -> None:
    apply = build_apply(schema=equivalence_base_schema, setup=ApplySetup())
    apply.calculator.outcome = replace(case.outcome, step=apply.step if case.outcome.validations else None)

    result = await apply.run()

    assert apply.recorded() == [(APPLY_REFUSE, case.expected_text)]
    assert apply.recorder.calls[-1].arguments == {"started": STARTED, "text": case.expected_text, "user_id": USER_ID}
    assert (apply.executor_calls, apply.announcer.notifications, apply.events.events) == ([], [], [])
    assert result == StagedApplyResult(
        status=StagedApplyStatus.REFUSED, schema_change_id=SCHEMA_CHANGE_ID, error=case.expected_text
    )
    await assert_both_locks_released(apply)


async def test_step_that_the_planner_refuses_is_refused_with_its_refusal(equivalence_base_schema: SchemaBranch) -> None:
    apply = build_apply(schema=equivalence_base_schema, setup=ApplySetup())
    assert apply.step is not None
    refusal = "'not_supported': TestingDevice branch None"
    refused_step = replace(apply.step, candidate=None, refusal=refusal)
    apply.calculator.outcome = StagedImpactOutcome(is_stored=True, step=refused_step, error=refusal)
    expected_text = f"{refusal}\n{STAGE_AGAIN_ADVICE}"

    result = await apply.run()

    assert apply.recorded() == [(APPLY_REFUSE, expected_text)]
    assert apply.executor_calls == []
    assert result == StagedApplyResult(
        status=StagedApplyStatus.REFUSED, schema_change_id=SCHEMA_CHANGE_ID, error=expected_text
    )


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

    assert apply.recorded() == [(APPLY_FAIL, MIGRATION_FAILURE)]
    assert apply.recorder.calls[-1].arguments == {"started": STARTED, "error": MIGRATION_FAILURE, "user_id": USER_ID}
    assert len(apply.executor_calls) == 1
    assert (apply.announcer.notifications, apply.events.events) == ([], [])
    (failure,) = find_logged_events(
        caplog, event="The apply of a staged schema change failed", schema_change_id=SCHEMA_CHANGE_ID
    )
    assert failure["exc_info"]
    await assert_both_locks_released(apply)


async def test_completion_that_raises_fails_the_apply_and_sends_no_event(equivalence_base_schema: SchemaBranch) -> None:
    apply = build_apply(
        schema=equivalence_base_schema,
        setup=ApplySetup(recorder_errors=ApplyRecorderErrors(completion=DatabaseError(message=DATABASE_ERROR))),
    )
    apply.executor.released.set()

    with pytest.raises(DatabaseError, match=f"^{re.escape(DATABASE_ERROR)}$"):
        await apply.run()

    assert [method for method, _ in apply.recorded()] == [APPLY_COMPLETE, APPLY_FAIL]
    assert apply.recorded()[-1] == (APPLY_FAIL, DATABASE_ERROR)
    assert (apply.announcer.notifications, apply.events.events) == ([], [])


async def test_failure_that_cannot_be_recorded_is_logged_and_the_error_of_the_update_is_raised(
    equivalence_base_schema: SchemaBranch, caplog: pytest.LogCaptureFixture
) -> None:
    apply = build_apply(
        schema=equivalence_base_schema,
        setup=ApplySetup(
            update_error=MigrationError(message=MIGRATION_FAILURE),
            recorder_errors=ApplyRecorderErrors(failure=DatabaseError(message=DATABASE_ERROR)),
        ),
    )
    apply.executor.released.set()

    with (
        caplog.at_level(logging.ERROR, logger="infrahub"),
        pytest.raises(MigrationError, match=f"^{MIGRATION_FAILURE}$"),
    ):
        await apply.run()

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
    await assert_both_locks_released(apply)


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
        expected_error="The impact of the staged schema change could not be calculated.",
    ),
    FailedBeforeUpdateCase(
        name="a_staged_change_whose_impact_cannot_be_replaced",
        setup=ApplySetup(is_impact_stored=False),
        expected_error="The impact of the staged schema change could not be calculated.",
    ),
]


@pytest.mark.parametrize("case", FAILED_BEFORE_UPDATE_CASES, ids=lambda case: case.name)
async def test_apply_is_recorded_as_failed_and_nothing_is_updated_for(
    equivalence_base_schema: SchemaBranch, case: FailedBeforeUpdateCase
) -> None:
    apply = build_apply(schema=equivalence_base_schema, setup=case.setup)

    result = await apply.run()

    assert apply.recorded() == [(APPLY_FAIL, case.expected_error)]
    assert (apply.executor_calls, apply.announcer.notifications, apply.events.events) == ([], [], [])
    assert result == StagedApplyResult(
        status=StagedApplyStatus.FAILED, schema_change_id=SCHEMA_CHANGE_ID, error=case.expected_error
    )
    await assert_both_locks_released(apply)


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

    assert apply.recorded() == [(APPLY_FAIL, DATABASE_ERROR)]
    assert (apply.executor_calls, apply.announcer.notifications, apply.events.events) == ([], [], [])
    await assert_both_locks_released(apply)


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
        name="a_branch_status_that_blocks",
        setup=ApplySetup(status_error=BranchNeedsRebaseError(identifier=BRANCH_NAME, message=REBASE_ERROR)),
        expected_error=REBASE_ERROR,
        expected_journal=[READ_BRANCH, CHECK_BRANCH_STATUS],
    ),
    RefusedBeforeStartCase(
        name="an_apply_that_runs",
        setup=ApplySetup(running_apply_started_at=Timestamp()),
        expected_error=APPLY_RUNNING,
        expected_journal=[],
    ),
    RefusedBeforeStartCase(
        name="an_apply_that_stopped_and_whose_lock_is_absent",
        setup=ApplySetup(running_apply_started_at=Timestamp(STAGED_AT)),
        expected_error=APPLY_STOPPED_WITHOUT_LOCK,
        expected_journal=[],
    ),
    RefusedBeforeStartCase(
        name="a_staged_change_that_is_gone_when_the_apply_starts",
        setup=ApplySetup(is_apply_started=False),
        expected_error=NO_STAGED_CHANGE,
        expected_journal=[READ_BRANCH, CHECK_BRANCH_STATUS, READ_SCHEMA, APPLY_START],
    ),
]


@pytest.mark.parametrize("case", REFUSED_BEFORE_START_CASES, ids=lambda case: case.name)
async def test_apply_is_refused_and_records_and_updates_nothing_for(
    equivalence_base_schema: SchemaBranch, case: RefusedBeforeStartCase
) -> None:
    apply = build_apply(schema=equivalence_base_schema, setup=case.setup)

    result = await apply.run()

    assert apply.journal == case.expected_journal
    assert (apply.recorded(), apply.executor_calls, apply.announcer.notifications, apply.events.events) == (
        [],
        [],
        [],
        [],
    )
    assert (result.status, result.error) == (StagedApplyStatus.REFUSED, case.expected_error)
    await assert_both_locks_released(apply)


async def test_apply_waits_for_the_apply_lock_of_its_branch(equivalence_base_schema: SchemaBranch) -> None:
    apply = build_apply(schema=equivalence_base_schema, setup=ApplySetup())
    apply.executor.released.set()
    lock = apply.lock_registry.get(name=BRANCH_NAME, namespace=SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE)

    async with lock:
        # A task that copies the context of the holder would enter the lock again without waiting.
        running = asyncio.create_task(apply.run(), context=contextvars.Context())
        for _ in range(NBR_EVENT_LOOP_TURNS):
            await asyncio.sleep(0)
        journal_while_locked = list(apply.journal)
    result = await running

    assert journal_while_locked == []
    assert result.status is StagedApplyStatus.APPLIED


async def test_apply_waits_for_the_schema_lock_while_it_holds_the_apply_lock(
    equivalence_base_schema: SchemaBranch,
) -> None:
    apply = build_apply(schema=equivalence_base_schema, setup=ApplySetup())
    apply.executor.released.set()
    apply_lock = apply.lock_registry.get(name=BRANCH_NAME, namespace=SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE)

    async with apply.lock_registry.global_schema_lock():
        running = asyncio.create_task(apply.run(), context=contextvars.Context())
        for _ in range(NBR_EVENT_LOOP_TURNS):
            await asyncio.sleep(0)
        while_locked = (list(apply.journal), await apply_lock.locked())
    result = await running

    assert while_locked == ([], True)
    assert result.status is StagedApplyStatus.APPLIED


async def test_apply_cancelled_during_the_update_is_completed_and_announced_then_raises_the_cancellation(
    equivalence_base_schema: SchemaBranch,
) -> None:
    apply = build_apply(schema=equivalence_base_schema, setup=ApplySetup())
    running = asyncio.create_task(apply.run())
    await apply.executor.started.wait()
    running.cancel()
    await asyncio.sleep(0)
    apply.executor.released.set()

    with pytest.raises(asyncio.CancelledError, match=r"^$"):
        await running

    assert [method for method, _ in apply.recorded()] == [APPLY_COMPLETE]
    assert len(apply.events.events) == 1
    assert len(apply.announcer.notifications) == 1
    await assert_both_locks_released(apply)


async def test_apply_cancelled_during_an_update_that_fails_is_recorded_as_failed_and_logs_the_error(
    equivalence_base_schema: SchemaBranch, caplog: pytest.LogCaptureFixture
) -> None:
    apply = build_apply(
        schema=equivalence_base_schema, setup=ApplySetup(update_error=MigrationError(message=MIGRATION_FAILURE))
    )

    with caplog.at_level(logging.ERROR, logger="infrahub"):
        running = asyncio.create_task(apply.run())
        await apply.executor.started.wait()
        running.cancel()
        await asyncio.sleep(0)
        apply.executor.released.set()
        with pytest.raises(asyncio.CancelledError, match=r"^$"):
            await running

    assert apply.recorded() == [(APPLY_FAIL, MIGRATION_FAILURE)]
    assert (apply.announcer.notifications, apply.events.events) == ([], [])
    (failure,) = find_logged_events(caplog, event=CANCELLED_APPLY_FAILURE_EVENT, schema_change_id=SCHEMA_CHANGE_ID)
    assert failure["exc_info"]
    await assert_both_locks_released(apply)


async def test_apply_cancelled_during_the_calculation_is_recorded_as_failed_and_updates_nothing(
    equivalence_base_schema: SchemaBranch,
) -> None:
    apply = build_apply(schema=equivalence_base_schema, setup=ApplySetup(is_calculation_gated=True))
    running = asyncio.create_task(apply.run())
    await apply.calculator.started.wait()
    running.cancel()

    with pytest.raises(asyncio.CancelledError, match=r"^$"):
        await running

    assert apply.recorded() == [(APPLY_FAIL, APPLY_CANCELLED)]
    assert (apply.executor_calls, apply.announcer.notifications, apply.events.events) == ([], [], [])
    await assert_both_locks_released(apply)
