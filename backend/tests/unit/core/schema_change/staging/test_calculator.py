from __future__ import annotations

import asyncio
import contextvars
import logging
import re
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

import pytest
from redis.exceptions import ConnectionError as RedisConnectionError

from infrahub.core.branch import Branch
from infrahub.core.constants import SchemaPathType
from infrahub.core.migrations.query.selection import MigrationKindCount
from infrahub.core.path import SchemaPath
from infrahub.core.schema_change.constants import (
    SCHEMA_CHANGE_STAGED_IMPACT_CANCELLED_ERROR,
    SCHEMA_CHANGE_STAGED_IMPACT_LOCK_NAMESPACE,
)
from infrahub.core.schema_change.enums import (
    SchemaChangeImpactStatus,
    SchemaChangeInvalidOperationReason,
    SchemaChangeStepDirection,
    SchemaChangeStepStatus,
    SchemaChangeValidationResult,
    SchemaOperationSection,
    SchemaOperationType,
)
from infrahub.core.schema_change.factory import build_schema_replay_planner
from infrahub.core.schema_change.impact_repository import build_running_staged_impact
from infrahub.core.schema_change.models import StagedOperationProblem
from infrahub.core.schema_change.operations import SchemaOperation
from infrahub.core.schema_change.replay.validation_runner import ValidationOutcome
from infrahub.core.schema_change.staging.branch_schema_reader import BranchSchemaState
from infrahub.core.schema_change.staging.calculator import StagedImpactCalculator, StagedImpactOutcome
from infrahub.core.timestamp import Timestamp
from infrahub.lock import InfrahubLock, InfrahubLockRegistry
from tests.adapters.lock import LockAction, LockTimeline, RecordingLockRegistry
from tests.constants import TestKind
from tests.helpers.lock import wait_until_waiting
from tests.unit.core.schema_change.helpers import schema_content_hashes, stated
from tests.unit.core.schema_change.replay.helpers import add_element, set_element_property, set_kind_property
from tests.unit.core.schema_change.staging.helpers import (
    BRANCH_NAME,
    DEFAULT_BRANCH_NAME,
    IMPACT_CHECK_INTERVAL_SECONDS,
    LOCK_TTL_SECONDS,
    READ_SCHEMA,
    SCHEMA_CHANGE_ID,
    STAGED_AT,
    STORE_TASK_ID,
    USER_ID,
    AcquireFailingLockRegistry,
    CalculatorCollaborators,
    CandidateDroppingStepPlanner,
    FixedBranchSchemaReader,
    FixedStagedSchemaChangeReader,
    ImpactFailure,
    ImpactStoreErrors,
    PausingStagedSchemaChangeReader,
    RaisingOperationChecker,
    RaisingStepPlanner,
    RecordingImpactStore,
    RecordingMigrationCounter,
    RecordingStepValidator,
    build_staged,
    build_staged_impact_calculator,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.models import SchemaUpdateValidationResult
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.models import SchemaChangeImpact
    from infrahub.core.schema_change.protocols import (
        SchemaChangeStepPlanner,
        StagedOperationFitChecker,
        StagedSchemaChangeReader,
    )

ATTRIBUTES = SchemaOperationSection.ATTRIBUTES
BRANCHED_FROM = "2026-03-01T08:00:00.000000Z"
MISSING_IMPACT_ID = "5c8e1f2d-7a3b-4e96-8d10-b2f4a6c9e357"
TASK_ID = "0d9f6c1e-3333-4b7a-8e21-6f5a4c3b2a10"
BRANCH_SCHEMA_HASH = "8f2b6d0c41a9e7355be1c0d47a96f213"
DEFAULT_BRANCH_SCHEMA_HASH = "1c7e9a03d5b84f62a0e3b9d81f47c256"
WAIT_TIMEOUT_SECONDS = 30
CALCULATION_LOCK_NAME = "schema-change-staged-impact.device-serials"
ATTRIBUTE_ADD = "node.attribute.add"
OPTIONAL_UPDATE = "attribute.optional.update"
DATABASE_ERROR = "Unable to connect to the database at bolt://database:7687"
REDIS_ERROR = "Error 111 connecting to cache:6379. Connection refused."
LOCK_ERROR = "The calculation failed while taking the lock of the branch. The log of its task holds the details."
READ_ERROR = "The calculation failed while reading the branch and its schema. The log of its task holds the details."
OPERATION_CHECK_ERROR = "The calculation failed while checking the operations. The log of its task holds the details."
PLANNING_ERROR = "The calculation failed while planning the schema change. The log of its task holds the details."
VALIDATION_ERROR = "The calculation failed while running the validations. The log of its task holds the details."
MIGRATION_COUNT_ERROR = "The calculation failed while counting the migrations. The log of its task holds the details."
STORE_ERROR = "The calculation failed while storing the impact. The log of its task holds the details."
AGNOSTIC_REFUSAL = "'not_supported': TestingDevice branch None"

ADD_SERIAL = add_element(
    kind=TestKind.DEVICE, section=ATTRIBUTES, definition={"name": "serial", "kind": "Text", "optional": True}
)
REQUIRE_PART_NUMBER = set_element_property(
    kind=TestKind.DEVICE, section=ATTRIBUTES, name="part_number", property_name="optional", value=False
)
LABEL_MISSING_ATTRIBUTE = set_element_property(
    kind=TestKind.DEVICE, section=ATTRIBUTES, name="asset_tag", property_name="label", value="Asset tag"
)
ADD_RACK_OF_MISSING_KIND = SchemaOperation(
    operation_type=SchemaOperationType.ELEMENT_ADD,
    kind=TestKind.TAG,
    section=SchemaOperationSection.RELATIONSHIPS,
    element_name="rack",
    value={"name": "rack", "peer": "TestingRack", "cardinality": "one", "optional": True},
)
MAKE_DEVICE_AGNOSTIC = set_kind_property(kind=TestKind.DEVICE, property_name="branch", value="agnostic")
SERIAL_COUNTS = (MigrationKindCount(kind=TestKind.DEVICE, node_count=12, deleted_count=0),)
PART_NUMBER_FAILED = ValidationOutcome(
    constraint_name=OPTIONAL_UPDATE,
    schema_path=SchemaPath(
        path_type=SchemaPathType.ATTRIBUTE,
        schema_kind=TestKind.DEVICE,
        field_name="part_number",
        property_name="optional",
    ),
    result=SchemaChangeValidationResult.FAILED,
    error=None,
    failing_nodes_total=1,
    failing_node_ids=("18a2cd60-1111-4a6b-9c3d-2e4f6a8b0c1d",),
    failing_node_details=("The node has no part number",),
    causes=(stated(position=1),),
)
NOT_STORED = StagedImpactOutcome(is_stored=False)


@dataclass
class Calculation:
    """A calculator of the impact of the schema change staged on a branch, with the doubles that it reads and writes."""

    calculator: StagedImpactCalculator
    impact: SchemaChangeImpact
    branch: Branch
    store: RecordingImpactStore
    validator: RecordingStepValidator
    counter: RecordingMigrationCounter
    journal: list[str]
    lock_registry: InfrahubLockRegistry

    async def run(self) -> StagedImpactOutcome:
        return await self.calculator.calculate(branch_name=BRANCH_NAME, impact_id=self.impact.uuid, task_id=TASK_ID)


@dataclass(frozen=True)
class CalculationSetup:
    """What a calculation finds stored, and the collaborators that replace the ones that raise nothing."""

    operations: Sequence[SchemaOperation] | None = (ADD_SERIAL,)
    """The operations of the schema change staged on the branch; none when the branch has none staged."""

    is_impact_stored: bool = True
    impact_status: SchemaChangeImpactStatus = SchemaChangeImpactStatus.RUNNING
    validator: RecordingStepValidator | None = None
    counter: RecordingMigrationCounter | None = None
    staged_read_error: Exception | None = None
    task_error: Exception | None = None
    branch_read_error: Exception | None = None
    operation_checker: StagedOperationFitChecker | None = None
    planner: SchemaChangeStepPlanner | None = None
    completion_error: Exception | None = None
    failure_error: Exception | None = None
    impact_read_error: Exception | None = None
    schema_changes: StagedSchemaChangeReader | None = None
    lock_registry: InfrahubLockRegistry | None = None


def build_calculation(*, schema: SchemaBranch, setup: CalculationSetup) -> Calculation:
    """Return a calculation on a branch whose schema and whose default branch schema are `schema`."""
    journal: list[str] = []
    impact = build_running_staged_impact(branch=BRANCH_NAME, at=Timestamp(STAGED_AT), user_id=USER_ID)
    if setup.impact_status is SchemaChangeImpactStatus.DONE:
        impact = replace(
            impact, status=setup.impact_status, branched_from=BRANCHED_FROM, schema_hash=BRANCH_SCHEMA_HASH
        )
    else:
        impact = replace(impact, status=setup.impact_status)
    branch = Branch(name=BRANCH_NAME, branched_from=BRANCHED_FROM)
    default_branch = Branch(name=DEFAULT_BRANCH_NAME, is_default=True)
    store = RecordingImpactStore(
        impact=impact if setup.is_impact_stored else None,
        journal=journal,
        errors=ImpactStoreErrors(
            task=setup.task_error,
            completion=setup.completion_error,
            failure=setup.failure_error,
            read=setup.impact_read_error,
        ),
    )
    validator = RecordingStepValidator() if setup.validator is None else setup.validator
    counter = RecordingMigrationCounter() if setup.counter is None else setup.counter
    lock_registry = InfrahubLockRegistry(local_only=True) if setup.lock_registry is None else setup.lock_registry
    calculator = build_staged_impact_calculator(
        impacts=store,
        schema_changes=FixedStagedSchemaChangeReader(
            staged={} if setup.operations is None else {BRANCH_NAME: build_staged(operations=setup.operations)},
            error=setup.staged_read_error,
        )
        if setup.schema_changes is None
        else setup.schema_changes,
        schema_reader=FixedBranchSchemaReader(
            states={
                BRANCH_NAME: BranchSchemaState(branch=branch, schema=schema, schema_hash=BRANCH_SCHEMA_HASH),
                DEFAULT_BRANCH_NAME: BranchSchemaState(
                    branch=default_branch, schema=schema, schema_hash=DEFAULT_BRANCH_SCHEMA_HASH
                ),
            },
            journal=journal,
            error=setup.branch_read_error,
        ),
        lock_registry=lock_registry,
        collaborators=CalculatorCollaborators(
            operation_checker=setup.operation_checker, planner=setup.planner, validator=validator, counter=counter
        ),
    )
    return Calculation(
        calculator=calculator,
        impact=impact,
        branch=branch,
        store=store,
        validator=validator,
        counter=counter,
        journal=journal,
        lock_registry=lock_registry,
    )


async def test_valid_change_completes_the_impact_with_one_step_and_what_the_calculation_read(
    equivalence_base_schema: SchemaBranch,
) -> None:
    calculation = build_calculation(
        schema=equivalence_base_schema,
        setup=CalculationSetup(
            operations=[ADD_SERIAL, REQUIRE_PART_NUMBER],
            validator=RecordingStepValidator(outcomes=[PART_NUMBER_FAILED]),
            counter=RecordingMigrationCounter(kind_counts={ATTRIBUTE_ADD: SERIAL_COUNTS}),
        ),
    )
    started_at = Timestamp()

    outcome = await calculation.run()

    (completion,) = calculation.store.completions
    assert completion.built is not None
    (built_step,) = completion.built.steps
    step = built_step.step
    assert step.candidate is not None
    assert (step.direction, step.schema_change.schema_change_id, step.operations, step.operation_positions) == (
        SchemaChangeStepDirection.DIRECT,
        SCHEMA_CHANGE_ID,
        (ADD_SERIAL, REQUIRE_PART_NUMBER),
        (0, 1),
    )
    assert (step.saves_schema, step.origin_schema) == (True, equivalence_base_schema)
    assert built_step.status is SchemaChangeStepStatus.WOULD_FAIL
    assert built_step.validations == (PART_NUMBER_FAILED,)
    assert [(planned.migration.migration_name, planned.kind_counts) for planned in built_step.migrations] == [
        (ATTRIBUTE_ADD, SERIAL_COUNTS),
        (OPTIONAL_UPDATE, ()),
    ]
    assert (completion.impact_id, completion.invalid_operations, completion.schema_error) == (
        calculation.impact.uuid,
        (),
        None,
    )
    assert (completion.facts.schema_hash, completion.facts.branched_from) == (
        BRANCH_SCHEMA_HASH,
        Timestamp(BRANCHED_FROM),
    )
    assert started_at <= completion.facts.calculated_at <= Timestamp()
    assert [(call.branch, call.is_isolated) for call in calculation.validator.calls] == [(calculation.branch, True)]
    assert [(call.branch, call.at) for call in calculation.counter.calls] == [
        (calculation.branch, completion.facts.calculated_at)
    ]
    assert calculation.store.failures == []
    assert outcome == StagedImpactOutcome(is_stored=True, validations=(PART_NUMBER_FAILED,), step=step)


async def test_task_of_the_calculation_is_stored_before_the_branch_and_its_schema_are_read(
    equivalence_base_schema: SchemaBranch,
) -> None:
    calculation = build_calculation(schema=equivalence_base_schema, setup=CalculationSetup())

    await calculation.run()

    assert calculation.store.task_ids == [TASK_ID]
    assert calculation.journal == [STORE_TASK_ID, READ_SCHEMA, READ_SCHEMA]


async def test_calculation_leaves_the_schema_of_the_branch_unchanged(equivalence_base_schema: SchemaBranch) -> None:
    calculation = build_calculation(
        schema=equivalence_base_schema, setup=CalculationSetup(operations=[ADD_SERIAL, REQUIRE_PART_NUMBER])
    )
    before = schema_content_hashes(equivalence_base_schema)

    await calculation.run()

    assert schema_content_hashes(equivalence_base_schema) == before


async def test_calculation_waits_for_the_lock_of_its_branch_and_releases_it(
    equivalence_base_schema: SchemaBranch,
) -> None:
    timeline = LockTimeline()
    lock_registry = RecordingLockRegistry(timeline=timeline)
    calculation = build_calculation(schema=equivalence_base_schema, setup=CalculationSetup(lock_registry=lock_registry))
    lock = lock_registry.get(
        name=BRANCH_NAME, namespace=SCHEMA_CHANGE_STAGED_IMPACT_LOCK_NAMESPACE, ttl=LOCK_TTL_SECONDS, renew=True
    )

    async with lock:
        # A task that copies the context of the holder would enter the lock again without waiting.
        running = asyncio.create_task(calculation.run(), context=contextvars.Context())
        await wait_until_waiting(timeline=timeline, name=CALCULATION_LOCK_NAME)
        written_while_locked = (list(calculation.store.task_ids), list(calculation.journal))
    outcome = await asyncio.wait_for(running, timeout=WAIT_TIMEOUT_SECONDS)

    assert [event.action for event in timeline.events if event.name == CALCULATION_LOCK_NAME] == [
        LockAction.WAIT,
        LockAction.ACQUIRE,
        LockAction.WAIT,
        LockAction.RELEASE,
        LockAction.ACQUIRE,
        LockAction.RELEASE,
    ]
    assert written_while_locked == ([], [])
    assert outcome.is_stored is True
    assert len(calculation.store.completions) == 1


async def test_calculation_cancelled_while_it_waits_for_the_lock_fails_the_impact_and_raises_the_cancellation(
    equivalence_base_schema: SchemaBranch,
) -> None:
    timeline = LockTimeline()
    lock_registry = RecordingLockRegistry(timeline=timeline)
    calculation = build_calculation(schema=equivalence_base_schema, setup=CalculationSetup(lock_registry=lock_registry))
    lock = lock_registry.get(
        name=BRANCH_NAME, namespace=SCHEMA_CHANGE_STAGED_IMPACT_LOCK_NAMESPACE, ttl=LOCK_TTL_SECONDS, renew=True
    )

    async with lock:
        running = asyncio.create_task(calculation.run(), context=contextvars.Context())
        await wait_until_waiting(timeline=timeline, name=CALCULATION_LOCK_NAME)
        running.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(running, timeout=WAIT_TIMEOUT_SECONDS)

    assert (calculation.store.failures, calculation.store.completions) == (
        [ImpactFailure(impact_id=calculation.impact.uuid, error=SCHEMA_CHANGE_STAGED_IMPACT_CANCELLED_ERROR)],
        [],
    )


async def test_calculation_cancelled_while_it_runs_fails_the_impact_releases_the_lock_and_raises_the_cancellation(
    equivalence_base_schema: SchemaBranch,
) -> None:
    reading = asyncio.Event()

    async def pause_forever() -> None:
        reading.set()
        await asyncio.Event().wait()

    calculation = build_calculation(
        schema=equivalence_base_schema,
        setup=CalculationSetup(schema_changes=PausingStagedSchemaChangeReader(pause=pause_forever)),
    )

    running = asyncio.create_task(calculation.run(), context=contextvars.Context())
    await asyncio.wait_for(reading.wait(), timeout=WAIT_TIMEOUT_SECONDS)
    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(running, timeout=WAIT_TIMEOUT_SECONDS)

    assert calculation.store.failures == [
        ImpactFailure(impact_id=calculation.impact.uuid, error=SCHEMA_CHANGE_STAGED_IMPACT_CANCELLED_ERROR)
    ]
    lock = calculation.lock_registry.get(
        name=BRANCH_NAME, namespace=SCHEMA_CHANGE_STAGED_IMPACT_LOCK_NAMESPACE, ttl=LOCK_TTL_SECONDS, renew=True
    )
    assert await lock.locked() is False


READING_THE_STAGED_CHANGE = "reading the staged schema change"


async def test_calculation_holds_a_renewed_lock_of_its_branch_while_it_runs(
    equivalence_base_schema: SchemaBranch,
) -> None:
    timeline = LockTimeline()
    lock_registry = RecordingLockRegistry(timeline=timeline)
    locks_read: list[tuple[int | None, bool] | None] = []

    async def read_the_lock() -> None:
        lock = lock_registry.get_existing(name=BRANCH_NAME, namespace=SCHEMA_CHANGE_STAGED_IMPACT_LOCK_NAMESPACE)
        locks_read.append(None if lock is None else (lock.ttl, lock.renew))
        timeline.checkpoint(READING_THE_STAGED_CHANGE)

    calculation = build_calculation(
        schema=equivalence_base_schema,
        setup=CalculationSetup(
            schema_changes=PausingStagedSchemaChangeReader(pause=read_the_lock), lock_registry=lock_registry
        ),
    )

    await calculation.run()

    assert locks_read == [(LOCK_TTL_SECONDS, True)]
    timeline.assert_held_at_checkpoint(CALCULATION_LOCK_NAME, READING_THE_STAGED_CHANGE)
    assert timeline.acquire_sequence() == [CALCULATION_LOCK_NAME]
    assert timeline.currently_held() == set()


@dataclass(frozen=True)
class NothingStoredCase:
    name: str
    setup: CalculationSetup


NOTHING_STORED_CASES: list[NothingStoredCase] = [
    NothingStoredCase(name="the_impact_is_gone", setup=CalculationSetup(is_impact_stored=False)),
    NothingStoredCase(name="the_staged_change_is_gone", setup=CalculationSetup(operations=None)),
    NothingStoredCase(
        name="the_impact_is_no_longer_running", setup=CalculationSetup(impact_status=SchemaChangeImpactStatus.DONE)
    ),
]


@pytest.mark.parametrize("case", NOTHING_STORED_CASES, ids=lambda case: case.name)
async def test_calculation_stores_and_reads_nothing_when(
    equivalence_base_schema: SchemaBranch, case: NothingStoredCase
) -> None:
    calculation = build_calculation(schema=equivalence_base_schema, setup=case.setup)

    outcome = await calculation.run()

    assert outcome == NOT_STORED
    assert (calculation.store.task_ids, calculation.store.completions, calculation.store.failures) == ([], [], [])
    assert calculation.journal == []
    assert (calculation.validator.calls, calculation.counter.calls) == ([], [])


async def test_operation_that_no_longer_fits_completes_the_impact_with_it_and_no_step(
    equivalence_base_schema: SchemaBranch,
) -> None:
    calculation = build_calculation(
        schema=equivalence_base_schema, setup=CalculationSetup(operations=[ADD_SERIAL, LABEL_MISSING_ATTRIBUTE])
    )
    problem = StagedOperationProblem(
        position=1, reason=SchemaChangeInvalidOperationReason.ELEMENT_REMOVED, current_value=None
    )

    outcome = await calculation.run()

    (completion,) = calculation.store.completions
    assert (completion.built, completion.invalid_operations, completion.schema_error) == (None, (problem,), None)
    assert (completion.facts.schema_hash, completion.facts.branched_from) == (
        BRANCH_SCHEMA_HASH,
        Timestamp(BRANCHED_FROM),
    )
    assert (calculation.validator.calls, calculation.counter.calls) == ([], [])
    assert outcome == StagedImpactOutcome(is_stored=True, invalid_operations=(problem,))


async def test_operations_that_produce_an_invalid_schema_complete_the_impact_with_its_error_and_no_step(
    equivalence_base_schema: SchemaBranch,
) -> None:
    calculation = build_calculation(
        schema=equivalence_base_schema, setup=CalculationSetup(operations=[ADD_RACK_OF_MISSING_KIND])
    )
    schema_error = "Unable to find the schema 'TestingRack' in the registry"

    outcome = await calculation.run()

    (completion,) = calculation.store.completions
    assert (completion.built, completion.invalid_operations, completion.schema_error) == (None, (), schema_error)
    assert (calculation.validator.calls, calculation.counter.calls) == ([], [])
    assert outcome == StagedImpactOutcome(is_stored=True, schema_error=schema_error)


async def test_step_that_the_planner_refuses_fails_the_impact_with_the_refusal(
    equivalence_base_schema: SchemaBranch,
) -> None:
    calculation = build_calculation(
        schema=equivalence_base_schema, setup=CalculationSetup(operations=[MAKE_DEVICE_AGNOSTIC])
    )

    outcome = await calculation.run()

    assert calculation.store.completions == []
    assert calculation.store.failures == [ImpactFailure(impact_id=calculation.impact.uuid, error=AGNOSTIC_REFUSAL)]
    assert (calculation.validator.calls, calculation.counter.calls) == ([], [])
    assert outcome.step is not None
    assert (outcome.step.refusal, outcome.step.candidate) == (AGNOSTIC_REFUSAL, None)
    assert outcome == StagedImpactOutcome(is_stored=True, step=outcome.step, error=AGNOSTIC_REFUSAL)


@dataclass(frozen=True)
class FailedStageCase:
    name: str
    error: str
    setup: CalculationSetup
    logged: str = DATABASE_ERROR
    """A text of the exception that the stage raised, which the log holds and the impact does not."""


FAILED_STAGE_CASES: list[FailedStageCase] = [
    FailedStageCase(
        name="reading_the_staged_change",
        error=READ_ERROR,
        setup=CalculationSetup(staged_read_error=RuntimeError(DATABASE_ERROR)),
    ),
    FailedStageCase(
        name="storing_the_task",
        error=READ_ERROR,
        setup=CalculationSetup(task_error=RuntimeError(DATABASE_ERROR)),
    ),
    FailedStageCase(
        name="reading_the_branch",
        error=READ_ERROR,
        setup=CalculationSetup(branch_read_error=RuntimeError(DATABASE_ERROR)),
    ),
    FailedStageCase(
        name="checking_the_operations",
        error=OPERATION_CHECK_ERROR,
        setup=CalculationSetup(operation_checker=RaisingOperationChecker(error=RuntimeError(DATABASE_ERROR))),
    ),
    FailedStageCase(
        name="planning",
        error=PLANNING_ERROR,
        setup=CalculationSetup(planner=RaisingStepPlanner(error=RuntimeError(DATABASE_ERROR))),
    ),
    FailedStageCase(
        name="planning_a_step_with_no_candidate",
        error=PLANNING_ERROR,
        setup=CalculationSetup(planner=CandidateDroppingStepPlanner(planner=build_schema_replay_planner())),
        logged=f"The step planned for the schema change {SCHEMA_CHANGE_ID} has no candidate",
    ),
    FailedStageCase(
        name="running_the_validations",
        error=VALIDATION_ERROR,
        setup=CalculationSetup(validator=RecordingStepValidator(error=RuntimeError(DATABASE_ERROR))),
    ),
    FailedStageCase(
        name="counting_the_migrations",
        error=MIGRATION_COUNT_ERROR,
        setup=CalculationSetup(
            counter=RecordingMigrationCounter(error=ExceptionGroup("counts", [RuntimeError(DATABASE_ERROR)]))
        ),
    ),
    FailedStageCase(
        name="pairing_the_migrations_with_fewer_counts",
        error=MIGRATION_COUNT_ERROR,
        setup=CalculationSetup(counter=RecordingMigrationCounter(leaves_counts_out=True)),
        logged="zip() argument 2 is shorter than argument 1",
    ),
    FailedStageCase(
        name="storing_the_impact",
        error=STORE_ERROR,
        setup=CalculationSetup(completion_error=RuntimeError(DATABASE_ERROR)),
    ),
]


@pytest.mark.parametrize("case", FAILED_STAGE_CASES, ids=lambda case: case.name)
async def test_stage_that_raises_fails_the_impact_with_the_text_of_the_stage_and_logs_the_exception(
    equivalence_base_schema: SchemaBranch, caplog: pytest.LogCaptureFixture, case: FailedStageCase
) -> None:
    calculation = build_calculation(schema=equivalence_base_schema, setup=case.setup)

    with caplog.at_level(logging.ERROR, logger="infrahub.tasks"):
        outcome = await calculation.run()

    assert calculation.store.completions == []
    assert calculation.store.failures == [ImpactFailure(impact_id=calculation.impact.uuid, error=case.error)]
    assert case.logged not in case.error
    assert outcome == StagedImpactOutcome(is_stored=True, error=case.error)
    (record,) = caplog.records
    assert record.getMessage() == (
        f"The calculation of the impact {calculation.impact.uuid} of the schema change staged on the branch "
        f"{BRANCH_NAME} failed"
    )
    assert case.logged in caplog.text
    lock = calculation.lock_registry.get(
        name=BRANCH_NAME, namespace=SCHEMA_CHANGE_STAGED_IMPACT_LOCK_NAMESPACE, ttl=LOCK_TTL_SECONDS, renew=True
    )
    assert await lock.locked() is False


@dataclass(frozen=True)
class LockNotTakenCase:
    name: str
    lock_registry: InfrahubLockRegistry
    logged: str
    """A text of the exception that taking the lock raised, which the log holds and the impact does not."""

    existing_lock: InfrahubLock | None = None
    """A lock of the branch that the registry holds before the calculation asks for it; the registry keeps a lock only
    while it is referenced."""


def build_lock_exists_without_renewal_case() -> LockNotTakenCase:
    lock_registry = InfrahubLockRegistry(local_only=True)
    return LockNotTakenCase(
        name="getting_a_lock_that_exists_without_renewal",
        lock_registry=lock_registry,
        existing_lock=lock_registry.get(
            name=BRANCH_NAME, namespace=SCHEMA_CHANGE_STAGED_IMPACT_LOCK_NAMESPACE, ttl=LOCK_TTL_SECONDS
        ),
        logged=(
            f"The lock {CALCULATION_LOCK_NAME} exists with the time to live {LOCK_TTL_SECONDS} and renew False, but "
            f"was requested with the time to live {LOCK_TTL_SECONDS} and renew True"
        ),
    )


LOCK_NOT_TAKEN_CASES: list[LockNotTakenCase] = [
    build_lock_exists_without_renewal_case(),
    LockNotTakenCase(
        name="acquiring_the_lock",
        lock_registry=AcquireFailingLockRegistry(error=RedisConnectionError(REDIS_ERROR)),
        logged=REDIS_ERROR,
    ),
]


@pytest.mark.parametrize("case", LOCK_NOT_TAKEN_CASES, ids=lambda case: case.name)
async def test_lock_that_cannot_be_taken_fails_the_impact_with_the_text_of_the_lock_and_logs_the_exception(
    equivalence_base_schema: SchemaBranch, caplog: pytest.LogCaptureFixture, case: LockNotTakenCase
) -> None:
    calculation = build_calculation(
        schema=equivalence_base_schema, setup=CalculationSetup(lock_registry=case.lock_registry)
    )

    with caplog.at_level(logging.ERROR, logger="infrahub.tasks"):
        outcome = await calculation.run()

    assert (calculation.store.task_ids, calculation.store.completions, calculation.journal) == ([], [], [])
    assert calculation.store.failures == [ImpactFailure(impact_id=calculation.impact.uuid, error=LOCK_ERROR)]
    assert outcome == StagedImpactOutcome(is_stored=True, error=LOCK_ERROR)
    (record,) = caplog.records
    assert record.getMessage() == (
        f"The calculation of the impact {calculation.impact.uuid} of the schema change staged on the branch "
        f"{BRANCH_NAME} failed"
    )
    assert case.logged in caplog.text


@dataclass(frozen=True)
class FailureNotStoredCase:
    name: str
    setup: CalculationSetup


FAILURE_NOT_STORED_CASES: list[FailureNotStoredCase] = [
    FailureNotStoredCase(
        name="after_a_stage_raised",
        setup=CalculationSetup(
            branch_read_error=RuntimeError("The branch could not be read"),
            failure_error=RuntimeError(DATABASE_ERROR),
        ),
    ),
    FailureNotStoredCase(
        name="after_taking_the_lock_raised",
        setup=CalculationSetup(
            lock_registry=AcquireFailingLockRegistry(error=RedisConnectionError(REDIS_ERROR)),
            failure_error=RuntimeError(DATABASE_ERROR),
        ),
    ),
    FailureNotStoredCase(
        name="for_a_step_that_the_planner_refuses",
        setup=CalculationSetup(operations=[MAKE_DEVICE_AGNOSTIC], failure_error=RuntimeError(DATABASE_ERROR)),
    ),
]


@pytest.mark.parametrize("case", FAILURE_NOT_STORED_CASES, ids=lambda case: case.name)
async def test_failure_that_cannot_be_stored_raises_and_releases_the_lock(
    equivalence_base_schema: SchemaBranch, case: FailureNotStoredCase
) -> None:
    calculation = build_calculation(schema=equivalence_base_schema, setup=case.setup)

    with pytest.raises(RuntimeError, match=rf"^{re.escape(DATABASE_ERROR)}$"):
        await calculation.run()

    assert (calculation.store.completions, calculation.store.failures) == ([], [])
    lock = calculation.lock_registry.get(
        name=BRANCH_NAME, namespace=SCHEMA_CHANGE_STAGED_IMPACT_LOCK_NAMESPACE, ttl=LOCK_TTL_SECONDS, renew=True
    )
    assert await lock.locked() is False


@dataclass(frozen=True)
class ImpossibleOutcomeCase:
    name: str
    invalid_operations: tuple[StagedOperationProblem, ...] = ()
    schema_error: str | None = None
    validations: tuple[ValidationOutcome, ...] = ()
    error: str | None = None
    message: str = ""


ELEMENT_REMOVED = StagedOperationProblem(
    position=1, reason=SchemaChangeInvalidOperationReason.ELEMENT_REMOVED, current_value=None
)
MISSING_RACK_ERROR = "Unable to find the schema 'TestingRack' in the registry"
INVALID_AND_MORE_MESSAGE = (
    "The outcome of a calculation holds invalid operations or a schema error together with validations, a step or "
    "an error"
)

IMPOSSIBLE_OUTCOME_CASES: list[ImpossibleOutcomeCase] = [
    ImpossibleOutcomeCase(
        name="invalid_operations_and_a_schema_error",
        invalid_operations=(ELEMENT_REMOVED,),
        schema_error=MISSING_RACK_ERROR,
        message="The outcome of a calculation holds both invalid operations and a schema error",
    ),
    ImpossibleOutcomeCase(
        name="invalid_operations_and_validations",
        invalid_operations=(ELEMENT_REMOVED,),
        validations=(PART_NUMBER_FAILED,),
        message=INVALID_AND_MORE_MESSAGE,
    ),
    ImpossibleOutcomeCase(
        name="a_schema_error_and_an_error",
        schema_error=MISSING_RACK_ERROR,
        error=STORE_ERROR,
        message=INVALID_AND_MORE_MESSAGE,
    ),
    ImpossibleOutcomeCase(
        name="an_error_and_validations",
        validations=(PART_NUMBER_FAILED,),
        error=STORE_ERROR,
        message="The outcome of a calculation holds both an error and validations",
    ),
]


@pytest.mark.parametrize("case", IMPOSSIBLE_OUTCOME_CASES, ids=lambda case: case.name)
def test_outcome_with_the_fields_of_two_kinds_of_outcome_is_refused(case: ImpossibleOutcomeCase) -> None:
    with pytest.raises(ValueError, match=f"^{re.escape(case.message)}$"):
        StagedImpactOutcome(
            is_stored=True,
            invalid_operations=case.invalid_operations,
            schema_error=case.schema_error,
            validations=case.validations,
            error=case.error,
        )


class ImpactReplacingStepValidator(RecordingStepValidator):
    """Replaces the impact as a later staging of the branch does, then runs until it is cancelled."""

    def __init__(self) -> None:
        super().__init__()
        self.impacts: RecordingImpactStore | None = None
        self.cancelled = asyncio.Event()

    async def run(
        self,
        *,
        branch: Branch,
        schema: SchemaBranch,
        validation: SchemaUpdateValidationResult,
        skip: frozenset[SchemaPath],
        is_isolated: bool,
    ) -> list[ValidationOutcome]:
        await super().run(branch=branch, schema=schema, validation=validation, skip=skip, is_isolated=is_isolated)
        if self.impacts is not None:
            self.impacts.impact = None
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            self.cancelled.set()
            raise
        return []


async def test_calculation_whose_impact_is_replaced_during_the_validations_stops_them_and_counts_no_migration(
    equivalence_base_schema: SchemaBranch,
) -> None:
    validator = ImpactReplacingStepValidator()
    calculation = build_calculation(schema=equivalence_base_schema, setup=CalculationSetup(validator=validator))
    validator.impacts = calculation.store

    outcome = await asyncio.wait_for(calculation.run(), timeout=WAIT_TIMEOUT_SECONDS)

    assert outcome == NOT_STORED
    assert validator.cancelled.is_set()
    assert calculation.counter.calls == []
    assert (calculation.store.completions, calculation.store.failures) == ([], [])


class SlowStepValidator(RecordingStepValidator):
    """Runs for several intervals of the impact check, so that the calculation reads its impact meanwhile."""

    async def run(
        self,
        *,
        branch: Branch,
        schema: SchemaBranch,
        validation: SchemaUpdateValidationResult,
        skip: frozenset[SchemaPath],
        is_isolated: bool,
    ) -> list[ValidationOutcome]:
        await asyncio.sleep(IMPACT_CHECK_INTERVAL_SECONDS * 5)
        return await super().run(
            branch=branch, schema=schema, validation=validation, skip=skip, is_isolated=is_isolated
        )


async def test_calculation_whose_impact_cannot_be_read_during_the_validations_stores_its_result(
    equivalence_base_schema: SchemaBranch,
) -> None:
    calculation = build_calculation(
        schema=equivalence_base_schema,
        setup=CalculationSetup(
            validator=SlowStepValidator(), impact_read_error=RedisConnectionError("database unavailable")
        ),
    )

    outcome = await asyncio.wait_for(calculation.run(), timeout=WAIT_TIMEOUT_SECONDS)

    assert outcome.is_stored is True
    assert len(calculation.store.completions) == 1
    assert calculation.store.reads > 0
