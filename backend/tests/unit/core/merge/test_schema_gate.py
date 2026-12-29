from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

import pytest
from neo4j.exceptions import ConnectionAcquisitionTimeoutError, ServiceUnavailable, SessionExpired
from structlog.testing import capture_logs

from infrahub.core.constants import SchemaOperationCause, SchemaPathType
from infrahub.core.merge.constraints import MergeConstraintValidationResult, build_merge_constraint_result
from infrahub.core.merge.gate_validation_recorder import MergeValidationRecorder
from infrahub.core.merge.operation_branches import OperationBranches
from infrahub.core.merge.schema_gate import (
    MERGE_REFUSED_BY_VALIDATIONS_ADVICE,
    MergeSchemaGate,
    MergeSchemaGateResult,
    build_refusal_text,
    refuse_merge_for_data_constraints,
)
from infrahub.core.migrations.query.selection import MigrationKindCount
from infrahub.core.models import SchemaItemCause, SchemaUpdateMigrationInfo
from infrahub.core.path import SchemaPath
from infrahub.core.schema_change.before_merge.models import BeforeMergeMigrationCounts
from infrahub.core.schema_change.before_merge.record_builder import BeforeMergeRecordBuilder
from infrahub.core.schema_change.enums import (
    SchemaChangeApplicationStatus,
    SchemaChangeImpactStatus,
    SchemaChangeStepStatus,
    SchemaChangeValidationResult,
)
from infrahub.core.schema_change.impact.impact_builder import ImpactValidationError, PlannedMigration
from infrahub.core.schema_change.merge_application_repository import CreatedMergeApplication
from infrahub.core.schema_change.record_errors import BeforeMergeSourceMissingError
from infrahub.core.schema_change.replay.validation_runner import ValidationOutcome
from infrahub.core.schema_change.validation_phrases import ValidationsAdvice
from infrahub.core.timestamp import Timestamp
from infrahub.core.validators.model import SchemaViolation
from infrahub.core.validators.models.validate_migration import SchemaValidatorPathResponseData
from infrahub.exceptions import (
    MERGE_DETAILS_NOT_SAVED_ADVICE,
    DatabaseError,
    MergeConflictsUnresolvedError,
    MergeConstraintsViolatedError,
    MergeRefusedError,
    MergeSchemaChangesRefusedError,
)
from tests.helpers.merge_application_doubles import (
    APPLICATION_ID,
    CLOSE_MERGE_APPLICATION,
    CREATE_MERGE_APPLICATION,
    DELETE_UNAPPLIED_MERGE_APPLICATIONS,
    RecordingMergeApplicationStore,
)
from tests.unit.core.schema_change.before_merge.helpers import RecordingConstraints, build_reading
from tests.unit.core.schema_change.replay.helpers import (
    ATTRIBUTES,
    add_element,
    rename_element,
    rename_kind,
    set_element_property,
)

from .helpers import (
    ASSET_TAG_PATH,
    CHECK_DATA_CONFLICTS,
    COUNT_MIGRATIONS,
    DEVICE_UNIQUENESS_PATH,
    NODE_VALUE,
    READ_BEFORE_MERGE,
    READ_NODE_IDS,
    SERIAL_OPTIONAL_PATH,
    SERIAL_UNIQUE_PATH,
    STORE_BEFORE_MERGE,
    VALIDATE_DATA,
    VALIDATE_STEPS,
    BeforeMergeCheckRequest,
    FixedBeforeMergeCheck,
    FixedBeforeMergeReader,
    RecordingBeforeMergeMigrationCounter,
    RecordingBeforeMergeNodeIdReader,
    RecordingBeforeMergeResultStore,
    RecordingBeforeMergeStepValidator,
    RecordingDataConflictGate,
    RecordingGateValidationRecorder,
    build_merge_plan,
    errored_outcome,
    failed_outcome,
    passed_outcome,
    planned_step,
    planned_steps,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from infrahub.core.branch import Branch
    from infrahub.core.merge.schema_plan_builder import MergeSchemaPlan
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.before_merge.record_builder import BeforeMergeRecords

READ_ORDER = [DELETE_UNAPPLIED_MERGE_APPLICATIONS, READ_BEFORE_MERGE]
VALIDATION_ORDER = [*READ_ORDER, CHECK_DATA_CONFLICTS, VALIDATE_STEPS, VALIDATE_DATA]
RESULT_ORDER = [READ_NODE_IDS, COUNT_MIGRATIONS, STORE_BEFORE_MERGE]
REFUSAL_ORDER = [CREATE_MERGE_APPLICATION, CLOSE_MERGE_APPLICATION]
DEFAULT_BRANCH_NAME = "main"
BRANCH_NAME = "feature"
DEVICE = "TestingDevice"
TAG = "TestingTag"
USER_ID = "4d0c7e2a-6b19-4f3e-8a52-c1d9e7f30b64"
MERGE_AT = "2026-12-07T10:00:00.000000Z"
ATLANTA_ID = "18a2cd60-1111-4a6b-9c3d-2e4f6a8b0c1d"
BOSTON_ID = "18a2cd60-2222-4a6b-9c3d-2e4f6a8b0c1d"
BRANCH_SCHEMA_CHANGE_ID = "schema-change-101"

MAKE_PART_NUMBER_UNIQUE = set_element_property(
    kind=DEVICE, section=ATTRIBUTES, name="part_number", property_name="unique", value=True
)
LABEL_HEIGHT = set_element_property(
    kind=DEVICE, section=ATTRIBUTES, name="height", property_name="label", value="Rack units"
)
RENAME_MANUFACTURER_TO_VENDOR = rename_element(kind=DEVICE, section=ATTRIBUTES, name="manufacturer", new_name="vendor")
RENAME_MANUFACTURER_TO_MAKER = rename_element(kind=DEVICE, section=ATTRIBUTES, name="manufacturer", new_name="maker")
RENAME_TAG_TO_LABEL = rename_kind(kind=TAG, namespace="Testing", name="Label")
PART_NUMBER_UNIQUE_PATH = SchemaPath(
    path_type=SchemaPathType.ATTRIBUTE, schema_kind=DEVICE, field_name="part_number", property_name="unique"
)
PART_NUMBER_IS_UNIQUE = ValidationOutcome(
    constraint_name="attribute.unique.update",
    schema_path=PART_NUMBER_UNIQUE_PATH,
    result=SchemaChangeValidationResult.PASSED,
    error=None,
    failing_nodes_total=0,
    failing_node_ids=(),
    failing_node_details=(),
    causes=(),
)
PART_NUMBER_HAS_DUPLICATES = ValidationOutcome(
    constraint_name="attribute.unique.update",
    schema_path=PART_NUMBER_UNIQUE_PATH,
    result=SchemaChangeValidationResult.FAILED,
    error=None,
    failing_nodes_total=2,
    failing_node_ids=(ATLANTA_ID, BOSTON_ID),
    failing_node_details=("part_number='PN-1'", "part_number='PN-1'"),
    causes=(),
)
RENAMED_ON_BOTH_BRANCHES_REFUSAL = (
    "Schema change 'schema_change_1' (version 1): Both branches renamed the attribute 'manufacturer' of "
    "'TestingDevice': the branch to 'maker', the default branch to 'vendor'. Make the branch's changes again on a new "
    "branch without the rename.\n"
    "Schema change 'schema_change_101' (version 101): Both branches renamed the attribute 'manufacturer' of "
    "'TestingDevice': the branch to 'maker', the default branch to 'vendor'. Make the branch's changes again on a new "
    "branch without the rename."
)
RENAMED_FIELD_REFUSAL = (
    "The default branch renamed the attribute 'manufacturer' of 'TestingDevice' to 'vendor', and the branch changed its "
    "value on 1 node (18a2cd60-1111-4a6b-9c3d-2e4f6a8b0c1d). Set the value of 'manufacturer' on the branch back to "
    "its value when the branch was created or last rebased, rebase the branch, then set the value again under the name "
    "'vendor'."
)
RENAMED_KIND_NODE_REFUSAL = (
    "The branch renamed the kind 'TestingTag' to 'TestingLabel', and the default branch deleted, added an attribute "
    "to or changed the peers of 1 node of that kind "
    "(18a2cd60-1111-4a6b-9c3d-2e4f6a8b0c1d). Make the branch's changes again on a new branch without the rename."
)
FAILED_VALIDATION_REFUSAL = (
    "Schema change 'schema_change_101' (version 101): The validation attribute.unique.update of the attribute "
    "'part_number' of 'TestingDevice' failed for 2 objects.\n"
    "Fix the objects that fail these validations, and merge again."
)
DETAILS_NOT_SAVED = "The details could not be saved. Run the pre-merge checks again."
DETAILS_SAVED = "See the pre-merge results on the source branch for details you have permission to view."
CONFLICT_REFUSAL = (
    "Unable to merge the branch 'feature', conflict resolution missing: "
    "data/18a2cd60-1111-4a6b-9c3d-2e4f6a8b0c1d/height/value"
)


@dataclass(frozen=True)
class GateHarness:
    """A gate built on doubles that share `order`, the names of their calls in the order they were made."""

    gate: MergeSchemaGate
    order: list[str]
    store: RecordingMergeApplicationStore
    reader: FixedBeforeMergeReader
    node_id_reader: RecordingBeforeMergeNodeIdReader
    counter: RecordingBeforeMergeMigrationCounter
    result_store: RecordingBeforeMergeResultStore
    conflict_gate: RecordingDataConflictGate
    before_merge_check: FixedBeforeMergeCheck
    source_branch: Branch
    destination_branch: Branch

    async def check(self) -> MergeSchemaGateResult:
        return await self.gate.check(merge_at=Timestamp(MERGE_AT), user_id=USER_ID)

    def stored_result(self) -> BeforeMergeRecords:
        ((branch, records),) = self.result_store.writes
        assert branch == records.impact.branch == BRANCH_NAME
        assert records.impact.status is SchemaChangeImpactStatus.DONE
        assert records.impact.calculated_by == USER_ID
        return records


def build_harness(
    plan: MergeSchemaPlan,
    *,
    merge_refusals: tuple[str, ...] = (),
    conflict_error: Exception | None = None,
    outcomes: Mapping[str, Sequence[ValidationOutcome]] | None = None,
    constraint_validator: RecordingConstraints | None = None,
) -> GateHarness:
    order: list[str] = []
    store = RecordingMergeApplicationStore(order=order)
    reading = replace(
        build_reading(plan=plan),
        merge_refusals=merge_refusals,
        refusals=tuple(message.replace(f" ({ATLANTA_ID})", "") for message in merge_refusals),
    )
    reader = FixedBeforeMergeReader(order=order, reading=reading)
    node_id_reader = RecordingBeforeMergeNodeIdReader(order=order)
    counter = RecordingBeforeMergeMigrationCounter(order=order)
    result_store = RecordingBeforeMergeResultStore(order=order)
    conflict_gate = RecordingDataConflictGate(order=order, error=conflict_error)
    before_merge_check = FixedBeforeMergeCheck(order=[], outcomes=outcomes or {})
    return GateHarness(
        gate=MergeSchemaGate(
            reader=reader,
            step_validator=RecordingBeforeMergeStepValidator(
                order=order,
                before_merge_check=before_merge_check,
                constraint_validator=constraint_validator or RecordingConstraints(),
            ),
            validation_recorder=MergeValidationRecorder(
                node_id_reader=node_id_reader,
                migration_counter=counter,
                record_builder=BeforeMergeRecordBuilder(),
                result_store=result_store,
            ),
            conflict_gate=conflict_gate,
            records=store,
            branches=OperationBranches(source=reading.branch, target=reading.default_branch),
            validations_advice=MERGE_REFUSED_BY_VALIDATIONS_ADVICE,
            details_not_saved_advice=MERGE_DETAILS_NOT_SAVED_ADVICE,
            data_constraints_refusal=refuse_merge_for_data_constraints,
        ),
        order=order,
        store=store,
        node_id_reader=node_id_reader,
        counter=counter,
        reader=reader,
        result_store=result_store,
        conflict_gate=conflict_gate,
        before_merge_check=before_merge_check,
        source_branch=reading.branch,
        destination_branch=reading.default_branch,
    )


def data_conflict() -> MergeConflictsUnresolvedError:
    return MergeConflictsUnresolvedError(conflict_paths=[f"data/{ATLANTA_ID}/height/value"], branch_name=BRANCH_NAME)


def refused_by_the_plan(base_schema: SchemaBranch) -> GateHarness:
    """Build the gate of a merge whose two sides renamed one attribute to two names."""
    plan = build_merge_plan(
        base_schema=base_schema,
        default_branch_changes=[[RENAME_MANUFACTURER_TO_VENDOR]],
        branch_changes=[[RENAME_MANUFACTURER_TO_MAKER]],
    )
    return build_harness(plan)


def refused_by_a_renamed_field(base_schema: SchemaBranch) -> GateHarness:
    """Build the gate of a merge whose branch changed a value of an attribute that the default branch renamed."""
    plan = build_merge_plan(
        base_schema=base_schema,
        default_branch_changes=[[RENAME_MANUFACTURER_TO_VENDOR]],
        branch_changes=[[MAKE_PART_NUMBER_UNIQUE]],
    )
    return build_harness(
        plan,
        merge_refusals=(RENAMED_FIELD_REFUSAL,),
        conflict_error=data_conflict(),
        outcomes={BRANCH_SCHEMA_CHANGE_ID: [PART_NUMBER_HAS_DUPLICATES]},
    )


def refused_by_a_changed_node_of_a_renamed_kind(base_schema: SchemaBranch) -> GateHarness:
    """Build the gate of a merge whose default branch changed a node of a kind that the branch renamed."""
    plan = build_merge_plan(base_schema=base_schema, branch_changes=[[RENAME_TAG_TO_LABEL]])
    return build_harness(plan, merge_refusals=(RENAMED_KIND_NODE_REFUSAL,), conflict_error=data_conflict())


def refused_by_a_validation(base_schema: SchemaBranch) -> GateHarness:
    """Build the gate of a merge whose branch made unique an attribute that two nodes hold with the same value."""
    plan = build_merge_plan(
        base_schema=base_schema, default_branch_changes=[[LABEL_HEIGHT]], branch_changes=[[MAKE_PART_NUMBER_UNIQUE]]
    )
    return build_harness(plan, outcomes={BRANCH_SCHEMA_CHANGE_ID: [PART_NUMBER_HAS_DUPLICATES]})


def refused_application_calls(harness: GateHarness, *, error: str) -> list[tuple[str, dict[str, object]]]:
    """Return the two writes that store the application of a refused merge with its steps and its error."""
    return [
        (
            CREATE_MERGE_APPLICATION,
            {
                "target_branch": DEFAULT_BRANCH_NAME,
                "source_branch": BRANCH_NAME,
                "branched_from": Timestamp(harness.source_branch.get_branched_from()),
                "at": Timestamp(MERGE_AT),
                "steps": planned_steps(harness.reader.reading.plan),
                "user_id": USER_ID,
            },
        ),
        (
            CLOSE_MERGE_APPLICATION,
            {
                "application_id": APPLICATION_ID,
                "status": SchemaChangeApplicationStatus.REFUSED,
                "error": error,
                "user_id": USER_ID,
            },
        ),
    ]


def writes_after_the_deletion(harness: GateHarness) -> list[tuple[str, dict[str, object]]]:
    (deletion, *writes) = harness.store.calls
    assert deletion.method == DELETE_UNAPPLIED_MERGE_APPLICATIONS
    return [(call.method, call.arguments) for call in writes]


async def test_check_deletes_the_application_of_the_previous_merge_that_is_not_applied_before_it_reads_the_plan(
    equivalence_base_schema: SchemaBranch,
) -> None:
    plan = build_merge_plan(base_schema=equivalence_base_schema, branch_changes=[[MAKE_PART_NUMBER_UNIQUE]])
    harness = build_harness(plan, outcomes={BRANCH_SCHEMA_CHANGE_ID: [PART_NUMBER_IS_UNIQUE]})

    await harness.check()

    assert harness.order[:2] == [DELETE_UNAPPLIED_MERGE_APPLICATIONS, READ_BEFORE_MERGE]
    assert harness.store.calls_of(DELETE_UNAPPLIED_MERGE_APPLICATIONS) == [{"branch": BRANCH_NAME, "batch_size": 500}]
    assert harness.reader.requests == [(harness.source_branch, harness.destination_branch, Timestamp(MERGE_AT))]


async def test_accepted_merge_without_steps_creates_no_application_or_result(
    equivalence_base_schema: SchemaBranch,
) -> None:
    plan = build_merge_plan(base_schema=equivalence_base_schema)
    harness = build_harness(plan)

    result = await harness.check()

    assert result == MergeSchemaGateResult(plan=plan, application_id=None, step_ids=())
    assert harness.order == VALIDATION_ORDER
    assert harness.conflict_gate.checked == [harness.source_branch]
    assert harness.result_store.writes == []


async def test_check_stores_a_refused_application_and_raises_for_a_step_that_the_plan_refuses(
    equivalence_base_schema: SchemaBranch,
) -> None:
    harness = refused_by_the_plan(equivalence_base_schema)

    with pytest.raises(MergeSchemaChangesRefusedError, match=rf"^{re.escape(RENAMED_ON_BOTH_BRANCHES_REFUSAL)}$"):
        await harness.check()

    assert writes_after_the_deletion(harness) == refused_application_calls(
        harness, error=RENAMED_ON_BOTH_BRANCHES_REFUSAL
    )
    assert harness.order == [*READ_ORDER, *REFUSAL_ORDER]


async def test_check_stores_a_refused_application_and_raises_for_a_value_changed_on_a_renamed_field(
    equivalence_base_schema: SchemaBranch,
) -> None:
    harness = refused_by_a_renamed_field(equivalence_base_schema)

    with pytest.raises(MergeSchemaChangesRefusedError, match=rf"^{re.escape(RENAMED_FIELD_REFUSAL)}$"):
        await harness.check()

    assert writes_after_the_deletion(harness) == refused_application_calls(harness, error=RENAMED_FIELD_REFUSAL)
    assert harness.order == [*READ_ORDER, *REFUSAL_ORDER]


async def test_check_stores_a_refused_application_and_raises_for_a_changed_node_of_a_renamed_kind(
    equivalence_base_schema: SchemaBranch,
) -> None:
    harness = refused_by_a_changed_node_of_a_renamed_kind(equivalence_base_schema)

    with pytest.raises(MergeSchemaChangesRefusedError, match=rf"^{re.escape(RENAMED_KIND_NODE_REFUSAL)}$"):
        await harness.check()

    assert writes_after_the_deletion(harness) == refused_application_calls(harness, error=RENAMED_KIND_NODE_REFUSAL)
    assert harness.order == [*READ_ORDER, *REFUSAL_ORDER]


async def test_check_stores_a_refused_application_without_steps_when_the_schema_changes_cannot_be_given(
    equivalence_base_schema: SchemaBranch,
) -> None:
    refusal = MergeRefusedError("The branch 'feature' freed the kind name 'TestingTag' and gave it to another kind.")
    harness = build_harness(build_merge_plan(base_schema=equivalence_base_schema))
    harness.reader.error = refusal

    with pytest.raises(MergeRefusedError, match=rf"^{re.escape(refusal.message)}$") as raised:
        await harness.check()

    assert raised.value is refusal
    assert harness.order == [*READ_ORDER, *REFUSAL_ORDER]
    assert (
        harness.reader.reading.plan.plan.default_on_branch == harness.reader.reading.plan.plan.branch_on_default == ()
    )
    assert writes_after_the_deletion(harness) == refused_application_calls(harness, error=refusal.message)


@pytest.mark.parametrize("with_steps", [False, True])
@pytest.mark.parametrize(
    ("conflict", "message"),
    [
        pytest.param(data_conflict(), CONFLICT_REFUSAL, id="proposed-change"),
        pytest.param(MergeRefusedError("Conflicting data"), "Conflicting data", id="direct"),
    ],
)
async def test_data_conflict_records_the_refusal_before_any_validation(
    equivalence_base_schema: SchemaBranch,
    with_steps: bool,
    conflict: MergeConflictsUnresolvedError | MergeRefusedError,
    message: str,
) -> None:
    plan = build_merge_plan(
        base_schema=equivalence_base_schema, branch_changes=[[MAKE_PART_NUMBER_UNIQUE]] if with_steps else []
    )
    harness = build_harness(plan, conflict_error=conflict)

    with pytest.raises(type(conflict), match=rf"^{re.escape(message)}$") as raised:
        await harness.check()

    assert raised.value is conflict
    assert harness.order == [*READ_ORDER, CHECK_DATA_CONFLICTS, *REFUSAL_ORDER]
    assert harness.result_store.writes == []
    assert writes_after_the_deletion(harness) == refused_application_calls(harness, error=message)


async def test_check_stores_a_refused_application_and_raises_for_a_validation_that_failed(
    equivalence_base_schema: SchemaBranch,
) -> None:
    harness = refused_by_a_validation(equivalence_base_schema)

    migration = PlannedMigration(
        migration=SchemaUpdateMigrationInfo(path=PART_NUMBER_UNIQUE_PATH, migration_name="attribute.unique.update"),
        kind_counts=(MigrationKindCount(kind=DEVICE, node_count=3, deleted_count=0),),
    )
    harness.counter.counts = BeforeMergeMigrationCounts(by_step=((), (migration,)))

    with pytest.raises(MergeSchemaChangesRefusedError, match=rf"^{re.escape(FAILED_VALIDATION_REFUSAL)}$"):
        await harness.check()

    assert writes_after_the_deletion(harness) == refused_application_calls(harness, error=FAILED_VALIDATION_REFUSAL)
    assert harness.order == [*VALIDATION_ORDER, CREATE_MERGE_APPLICATION, *RESULT_ORDER, CLOSE_MERGE_APPLICATION]
    assert harness.counter.node_ids == [harness.node_id_reader.node_ids]
    first, failed = harness.stored_result().steps
    assert (first.step.status, failed.step.status) == (SchemaChangeStepStatus.PASSES, SchemaChangeStepStatus.WOULD_FAIL)
    (counted,) = failed.migrations
    assert counted.migration.kind_counts == migration.kind_counts
    (validation,) = failed.validations
    assert validation.validation.failing_node_ids == (ATLANTA_ID, BOSTON_ID)


async def test_check_creates_the_application_and_returns_the_ids_of_its_steps_when_every_validation_passes(
    equivalence_base_schema: SchemaBranch,
) -> None:
    plan = build_merge_plan(
        base_schema=equivalence_base_schema,
        default_branch_changes=[[RENAME_MANUFACTURER_TO_VENDOR]],
        branch_changes=[[MAKE_PART_NUMBER_UNIQUE], [LABEL_HEIGHT]],
    )
    harness = build_harness(
        plan,
        outcomes={BRANCH_SCHEMA_CHANGE_ID: [PART_NUMBER_IS_UNIQUE], "schema-change-102": []},
    )

    result = await harness.check()

    assert result == MergeSchemaGateResult(
        plan=plan,
        application_id=APPLICATION_ID,
        step_ids=("step-0", "step-1", "step-2"),
    )
    assert harness.result_store.writes == []
    assert harness.order == [*VALIDATION_ORDER, CREATE_MERGE_APPLICATION]
    assert harness.before_merge_check.requests == [
        BeforeMergeCheckRequest(
            branch=harness.source_branch, default_branch=harness.destination_branch, plan=plan, user_id=USER_ID
        )
    ]
    assert len(planned_steps(plan)) == 3
    assert writes_after_the_deletion(harness) == [
        (
            CREATE_MERGE_APPLICATION,
            {
                "target_branch": DEFAULT_BRANCH_NAME,
                "source_branch": BRANCH_NAME,
                "branched_from": Timestamp(harness.source_branch.get_branched_from()),
                "at": Timestamp(MERGE_AT),
                "steps": planned_steps(plan),
                "user_id": USER_ID,
            },
        )
    ]


async def test_recorder_of_an_accepted_merge_with_steps_gets_the_created_application(
    equivalence_base_schema: SchemaBranch,
) -> None:
    recorder = RecordingGateValidationRecorder()
    harness = build_harness(
        build_merge_plan(base_schema=equivalence_base_schema, branch_changes=[[MAKE_PART_NUMBER_UNIQUE]]),
        outcomes={BRANCH_SCHEMA_CHANGE_ID: [PART_NUMBER_IS_UNIQUE]},
    )
    harness.gate.validation_recorder = recorder

    await harness.check()

    (recorded,) = recorder.records
    assert recorded.application == CreatedMergeApplication(application_id=APPLICATION_ID, step_ids=("step-0",))
    assert recorded.reading is harness.reader.reading
    assert recorded.user_id == USER_ID
    (step,) = recorded.validation.steps
    assert (step.status, step.validations) == (SchemaChangeStepStatus.PASSES, (PART_NUMBER_IS_UNIQUE,))


async def test_refusal_by_validations_ends_with_the_advice_that_the_gate_was_given(
    equivalence_base_schema: SchemaBranch,
) -> None:
    advice = ValidationsAdvice(failed="Fix the objects, and rebase again.", could_not_run="Rebase again.")
    harness = build_harness(
        build_merge_plan(base_schema=equivalence_base_schema, branch_changes=[[MAKE_PART_NUMBER_UNIQUE]]),
        outcomes={BRANCH_SCHEMA_CHANGE_ID: [PART_NUMBER_HAS_DUPLICATES]},
    )
    harness.gate.validations_advice = advice

    with pytest.raises(MergeSchemaChangesRefusedError) as raised:
        await harness.check()

    assert raised.value.message == (
        "Schema change 'schema_change_101' (version 101): The validation attribute.unique.update of the attribute "
        f"'part_number' of 'TestingDevice' failed for 2 objects.\n{advice.failed}"
    )


@dataclass(frozen=True)
class RefusalCase:
    name: str
    refused: Callable[[SchemaBranch], GateHarness]
    refusal_text: str


REFUSAL_CASES: list[RefusalCase] = [
    RefusalCase(name="refused_by_the_plan", refused=refused_by_the_plan, refusal_text=RENAMED_ON_BOTH_BRANCHES_REFUSAL),
    RefusalCase(
        name="refused_by_a_renamed_field", refused=refused_by_a_renamed_field, refusal_text=RENAMED_FIELD_REFUSAL
    ),
    RefusalCase(
        name="refused_by_a_changed_node_of_a_renamed_kind",
        refused=refused_by_a_changed_node_of_a_renamed_kind,
        refusal_text=RENAMED_KIND_NODE_REFUSAL,
    ),
    RefusalCase(
        name="refused_by_a_validation", refused=refused_by_a_validation, refusal_text=FAILED_VALIDATION_REFUSAL
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in REFUSAL_CASES])
async def test_refusal_logs_no_traceback(
    test_case: RefusalCase, equivalence_base_schema: SchemaBranch, caplog: pytest.LogCaptureFixture
) -> None:
    harness = test_case.refused(equivalence_base_schema)

    with (
        caplog.at_level(logging.DEBUG),
        pytest.raises(MergeSchemaChangesRefusedError, match=rf"^{re.escape(test_case.refusal_text)}$"),
    ):
        await harness.check()

    assert len(harness.store.calls_of(CLOSE_MERGE_APPLICATION)) == 1
    assert [record.getMessage() for record in caplog.records if record.exc_info] == []


def test_refusal_text_lists_each_refused_step_then_each_refusal_of_the_merge_as_a_whole() -> None:
    text = build_refusal_text(
        steps=[
            planned_step(schema_change_id="schema-change-1", version=4, summary="infradevice_serial_update"),
            planned_step(
                schema_change_id="schema-change-2",
                version=5,
                summary="infradevice_asset_tag_add",
                refusal=(
                    "Both branches added the attribute 'asset_tag' of 'InfraDevice'. Remove it on the branch, or "
                    "rename it on the branch."
                ),
            ),
            planned_step(
                schema_change_id="schema-change-3",
                version=6,
                summary="infradevice_rack_remove",
                refusal=(
                    "The default branch removed the attribute 'rack' of 'InfraDevice', which the branch changed. "
                    "Remove it on the branch as well."
                ),
            ),
        ],
        refusals=["The default branch renamed the attribute 'model' of 'InfraDevice', whose value the branch changed."],
        validations={},
        validations_advice=MERGE_REFUSED_BY_VALIDATIONS_ADVICE,
    )

    assert text == (
        "Schema change 'infradevice_asset_tag_add' (version 5): Both branches added the attribute 'asset_tag' of "
        "'InfraDevice'. Remove it on the branch, or rename it on the branch.\n"
        "Schema change 'infradevice_rack_remove' (version 6): The default branch removed the attribute 'rack' of "
        "'InfraDevice', which the branch changed. Remove it on the branch as well.\n"
        "The default branch renamed the attribute 'model' of 'InfraDevice', whose value the branch changed."
    )


def test_refusal_text_has_one_line_for_two_steps_with_the_same_description_and_refusal() -> None:
    refusal = (
        "Both branches renamed the attribute 'comment' of 'InfraDevice': the branch to 'remark', the default branch "
        "to 'notes'. Make the branch's changes again on a new branch without the rename."
    )

    text = build_refusal_text(
        steps=[
            planned_step(
                schema_change_id="schema-change-1", version=4, summary="infradevice_comment_update", refusal=refusal
            ),
            planned_step(
                schema_change_id="schema-change-2", version=4, summary="infradevice_comment_update", refusal=refusal
            ),
        ],
        refusals=[],
        validations={},
        validations_advice=MERGE_REFUSED_BY_VALIDATIONS_ADVICE,
    )

    assert text == f"Schema change 'infradevice_comment_update' (version 4): {refusal}"


def test_refusal_text_describes_each_validation_that_did_not_pass_then_gives_the_advice_for_each_result() -> None:
    text = build_refusal_text(
        steps=[
            planned_step(schema_change_id="schema-change-1", version=4, summary="infradevice_serial_update"),
            planned_step(schema_change_id="schema-change-2", version=5, summary="infradevice_asset_tag_add"),
            planned_step(schema_change_id="schema-change-3", version=6, summary="infradevice_rack_remove"),
        ],
        refusals=[],
        validations={
            "schema-change-3": [
                errored_outcome(constraint_name="node.uniqueness_constraints.update", path=DEVICE_UNIQUENESS_PATH)
            ],
            "schema-change-1": [
                passed_outcome(constraint_name="attribute.unique.update", path=SERIAL_UNIQUE_PATH),
                failed_outcome(constraint_name="attribute.optional.update", path=SERIAL_OPTIONAL_PATH, total=12),
            ],
            "schema-change-2": [passed_outcome(constraint_name="attribute.unique.update", path=ASSET_TAG_PATH)],
        },
        validations_advice=MERGE_REFUSED_BY_VALIDATIONS_ADVICE,
    )

    assert text == (
        "Schema change 'infradevice_serial_update' (version 4): The validation attribute.optional.update of the "
        "attribute 'serial' of 'InfraDevice' failed for 12 objects.\n"
        "Schema change 'infradevice_rack_remove' (version 6): The validation node.uniqueness_constraints.update of "
        "the kind 'InfraDevice' could not run.\n"
        "Fix the objects that fail these validations, and merge again.\n"
        "Merge again to run the validations that could not run."
    )


def test_refusal_text_names_the_causes_of_a_validation_by_the_operations_of_its_schema_change() -> None:
    text = build_refusal_text(
        steps=[
            planned_step(
                schema_change_id="schema-change-1",
                version=4,
                summary="infradevice_serial_update_and_1_more",
                operations=(
                    add_element(
                        kind="InfraDevice",
                        section=ATTRIBUTES,
                        definition={"name": "asset_tag", "kind": "Text", "optional": True},
                    ),
                    set_element_property(
                        kind="InfraDevice", section=ATTRIBUTES, name="serial", property_name="optional", value=False
                    ),
                ),
            )
        ],
        refusals=[],
        validations={
            "schema-change-1": [
                failed_outcome(
                    constraint_name="attribute.optional.update",
                    path=SERIAL_OPTIONAL_PATH,
                    total=1,
                    causes=(SchemaItemCause(operation_position=1, cause=SchemaOperationCause.STATED),),
                )
            ]
        },
        validations_advice=MERGE_REFUSED_BY_VALIDATIONS_ADVICE,
    )

    assert text == (
        "Schema change 'infradevice_serial_update_and_1_more' (version 4): The validation attribute.optional.update "
        "of the attribute 'serial' of 'InfraDevice' failed for 1 object. Cause: the change of 'optional' on the "
        "attribute 'serial' of 'InfraDevice'.\n"
        "Fix the objects that fail these validations, and merge again."
    )
    assert NODE_VALUE not in text


async def test_check_refuses_a_validation_that_failed_without_a_failing_node_or_an_error(
    equivalence_base_schema: SchemaBranch,
) -> None:
    plan = build_merge_plan(
        base_schema=equivalence_base_schema,
        default_branch_changes=[[LABEL_HEIGHT]],
        branch_changes=[[MAKE_PART_NUMBER_UNIQUE]],
    )
    no_failing_node = replace(
        PART_NUMBER_HAS_DUPLICATES, failing_nodes_total=0, failing_node_ids=(), failing_node_details=()
    )
    harness = build_harness(plan, outcomes={BRANCH_SCHEMA_CHANGE_ID: [no_failing_node]})
    refusal_text = (
        "Schema change 'schema_change_101' (version 101): The validation attribute.unique.update of the attribute "
        "'part_number' of 'TestingDevice' failed for 0 objects.\n"
        "Fix the objects that fail these validations, and merge again."
    )

    with pytest.raises(MergeSchemaChangesRefusedError, match=rf"^{re.escape(refusal_text)}$"):
        await harness.check()

    assert writes_after_the_deletion(harness) == refused_application_calls(harness, error=refusal_text)


@dataclass(frozen=True)
class FailingWriteCase:
    name: str
    failing_write: str
    event: str


FAILING_WRITE_CASES: list[FailingWriteCase] = [
    FailingWriteCase(
        name="create",
        failing_write=CREATE_MERGE_APPLICATION,
        event="merge.schema_gate.refused_application_not_created",
    ),
    FailingWriteCase(
        name="close", failing_write=CLOSE_MERGE_APPLICATION, event="merge.schema_gate.refused_application_not_closed"
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in FAILING_WRITE_CASES])
async def test_check_raises_the_refusal_and_logs_the_error_when_a_write_of_the_refused_application_fails(
    test_case: FailingWriteCase, equivalence_base_schema: SchemaBranch
) -> None:
    harness = refused_by_a_validation(equivalence_base_schema)
    error = DatabaseError(message="Unable to connect to the database")
    if test_case.failing_write == CREATE_MERGE_APPLICATION:
        harness.store.create_error = error
    else:
        harness.store.close_error = error

    with (
        capture_logs() as logs,
        pytest.raises(MergeSchemaChangesRefusedError, match=rf"^{re.escape(FAILED_VALIDATION_REFUSAL)}$"),
    ):
        await harness.check()

    assert [(entry["event"], entry["exc_info"]) for entry in logs] == [(test_case.event, True)]
    assert len(harness.store.calls_of(CREATE_MERGE_APPLICATION)) == 1
    assert len(harness.store.calls_of(CLOSE_MERGE_APPLICATION)) == (
        1 if test_case.failing_write == CLOSE_MERGE_APPLICATION else 0
    )


async def test_refused_step_and_rename_are_reported_together_before_checking_data_conflicts(
    equivalence_base_schema: SchemaBranch,
) -> None:
    plan = build_merge_plan(
        base_schema=equivalence_base_schema, branch_changes=[[MAKE_PART_NUMBER_UNIQUE], [LABEL_HEIGHT]]
    )
    first, second = plan.plan.branch_on_default
    refusal = "The default branch removed the attribute 'height' of 'TestingDevice', which the branch changed."
    refused = replace(second, refusal=refusal, candidate=None)
    plan = replace(plan, plan=replace(plan.plan, branch_on_default=(first, refused), final_schema=None))
    harness = build_harness(
        plan,
        merge_refusals=(RENAMED_FIELD_REFUSAL,),
        conflict_error=data_conflict(),
        outcomes={BRANCH_SCHEMA_CHANGE_ID: [PART_NUMBER_HAS_DUPLICATES]},
    )

    with pytest.raises(MergeSchemaChangesRefusedError) as raised:
        await harness.check()

    message = f"Schema change 'schema_change_102' (version 102): {refusal}\n{RENAMED_FIELD_REFUSAL}"
    assert raised.value.message == message
    assert writes_after_the_deletion(harness) == refused_application_calls(harness, error=message)
    assert harness.order == [*READ_ORDER, *REFUSAL_ORDER]
    assert harness.result_store.writes == []


@pytest.mark.parametrize(
    ("stage", "error"),
    [
        pytest.param(READ_NODE_IDS, SessionExpired("Expired"), id="read"),
        pytest.param(COUNT_MIGRATIONS, SessionExpired("Expired"), id="count"),
        pytest.param(
            COUNT_MIGRATIONS,
            ExceptionGroup(
                "Counts",
                [
                    SessionExpired("Expired"),
                    ServiceUnavailable("Disconnected"),
                    ConnectionAcquisitionTimeoutError("Pool exhausted"),
                ],
            ),
            id="grouped-counts",
        ),
        pytest.param(STORE_BEFORE_MERGE, DatabaseError(message="Unavailable"), id="write"),
        pytest.param(STORE_BEFORE_MERGE, SessionExpired("Expired"), id="write-session"),
        pytest.param(STORE_BEFORE_MERGE, BeforeMergeSourceMissingError("Missing schema change"), id="missing"),
    ],
)
async def test_failure_to_store_the_result_preserves_the_refusal(
    equivalence_base_schema: SchemaBranch, stage: str, error: Exception
) -> None:
    harness = refused_by_a_validation(equivalence_base_schema)
    if stage == READ_NODE_IDS:
        harness.node_id_reader.error = error
    elif stage == COUNT_MIGRATIONS:
        harness.counter.error = error
    else:
        harness.result_store.error = error

    with capture_logs() as logs, pytest.raises(MergeSchemaChangesRefusedError) as raised:
        await harness.check()

    message = f"{FAILED_VALIDATION_REFUSAL}\n{DETAILS_NOT_SAVED}"
    assert raised.value.message == message
    assert [(entry["event"], entry["exc_info"]) for entry in logs] == [("merge.schema_gate.result_not_stored", True)]
    assert harness.order == [
        *VALIDATION_ORDER,
        CREATE_MERGE_APPLICATION,
        *RESULT_ORDER[: RESULT_ORDER.index(stage) + 1],
        CLOSE_MERGE_APPLICATION,
    ]
    assert harness.result_store.writes == []
    assert writes_after_the_deletion(harness) == refused_application_calls(harness, error=message)


@pytest.mark.parametrize("error", [asyncio.CancelledError(), ValueError("Invalid migration")])
async def test_count_propagates_cancellation_and_unexpected_errors(
    equivalence_base_schema: SchemaBranch, error: BaseException
) -> None:
    harness = refused_by_a_validation(equivalence_base_schema)
    harness.counter.error = error

    with pytest.raises(type(error), match=rf"^{re.escape(str(error))}$") as raised:
        await harness.check()

    assert raised.value is error
    assert harness.order == [*VALIDATION_ORDER, CREATE_MERGE_APPLICATION, READ_NODE_IDS, COUNT_MIGRATIONS]


async def test_unexpected_store_error_propagates(equivalence_base_schema: SchemaBranch) -> None:
    harness = refused_by_a_validation(equivalence_base_schema)
    harness.result_store.error = ValueError("The pre-merge result belongs to a different branch")

    with pytest.raises(ValueError, match=r"^The pre-merge result belongs to a different branch$"):
        await harness.check()

    assert harness.order == [*VALIDATION_ORDER, CREATE_MERGE_APPLICATION, *RESULT_ORDER]
    assert harness.result_store.writes == []


async def test_unexpected_error_in_a_group_of_count_failures_propagates(equivalence_base_schema: SchemaBranch) -> None:
    harness = refused_by_a_validation(equivalence_base_schema)
    unexpected = ValueError("Invalid migration")
    harness.counter.error = ExceptionGroup("Counts", [SessionExpired("Expired"), unexpected])

    with pytest.raises(ExceptionGroup, match=r"^Counts") as raised:
        await harness.check()

    assert raised.value.exceptions == (unexpected,)
    assert harness.result_store.writes == []


async def test_failed_step_refuses_even_when_the_data_validation_raises(equivalence_base_schema: SchemaBranch) -> None:
    harness = build_harness(
        build_merge_plan(base_schema=equivalence_base_schema, branch_changes=[[MAKE_PART_NUMBER_UNIQUE]]),
        outcomes={BRANCH_SCHEMA_CHANGE_ID: [PART_NUMBER_HAS_DUPLICATES]},
        constraint_validator=RecordingConstraints(error=RuntimeError("Workflow failed")),
    )

    with capture_logs() as logs, pytest.raises(MergeSchemaChangesRefusedError) as raised:
        await harness.check()

    message = f"{FAILED_VALIDATION_REFUSAL}\n{DETAILS_NOT_SAVED}"
    assert raised.value.message == message
    assert [(entry["event"], entry["exc_info"]) for entry in logs] == [
        ("merge.schema_gate.data_validation_failed", True)
    ]
    assert harness.order == [*VALIDATION_ORDER, *REFUSAL_ORDER]
    assert harness.result_store.writes == []
    assert writes_after_the_deletion(harness) == refused_application_calls(harness, error=message)


async def test_accepted_merge_with_steps_requires_an_application(equivalence_base_schema: SchemaBranch) -> None:
    harness = build_harness(build_merge_plan(base_schema=equivalence_base_schema, branch_changes=[[LABEL_HEIGHT]]))
    harness.store.create_error = SessionExpired("Expired")

    with pytest.raises(SessionExpired, match=r"^Expired$"):
        await harness.check()

    assert harness.order == [*VALIDATION_ORDER, CREATE_MERGE_APPLICATION]


async def test_step_checker_error_refuses_the_merge_without_storing_the_raw_error(
    equivalence_base_schema: SchemaBranch,
) -> None:
    plan = build_merge_plan(base_schema=equivalence_base_schema, branch_changes=[[MAKE_PART_NUMBER_UNIQUE]])
    error = errored_outcome(constraint_name="attribute.unique.update", path=PART_NUMBER_UNIQUE_PATH)
    harness = build_harness(plan, outcomes={BRANCH_SCHEMA_CHANGE_ID: [error]})

    with pytest.raises(MergeSchemaChangesRefusedError) as raised:
        await harness.check()

    assert raised.value.message == (
        "Schema change 'schema_change_101' (version 101): The validation attribute.unique.update of the attribute "
        "'part_number' of 'TestingDevice' could not run.\n"
        "Merge again to run the validations that could not run."
    )
    (step,) = harness.stored_result().steps
    (record,) = step.validations
    assert (record.validation.result, record.validation.error) == (SchemaChangeValidationResult.ERROR, None)


async def test_step_validation_exception_stops_before_data_validation(equivalence_base_schema: SchemaBranch) -> None:
    harness = refused_by_a_validation(equivalence_base_schema)
    error = RuntimeError("The workflow failed")
    harness.before_merge_check.error = error

    with pytest.raises(ImpactValidationError, match=r"^The validations of the schema changes could not run$") as raised:
        await harness.check()

    assert raised.value.__cause__ is error
    assert harness.order == [*READ_ORDER, CHECK_DATA_CONFLICTS, VALIDATE_STEPS]
    assert harness.result_store.writes == []
    assert writes_after_the_deletion(harness) == []


async def test_data_validation_exception_without_a_failed_step_stops_the_merge(
    equivalence_base_schema: SchemaBranch,
) -> None:
    error = RuntimeError("The workflow failed")
    harness = build_harness(
        build_merge_plan(base_schema=equivalence_base_schema), constraint_validator=RecordingConstraints(error=error)
    )

    with pytest.raises(ImpactValidationError, match=r"^The validations of the data changes could not run$") as raised:
        await harness.check()

    assert raised.value.__cause__ is error
    assert harness.result_store.writes == []
    assert writes_after_the_deletion(harness) == []


async def test_data_checker_error_refuses_the_merge_without_storing_the_raw_error(
    equivalence_base_schema: SchemaBranch,
) -> None:
    plan = build_merge_plan(base_schema=equivalence_base_schema, branch_changes=[[LABEL_HEIGHT]])
    constraints = build_merge_constraint_result(
        responses=[
            SchemaValidatorPathResponseData(
                constraint_name="attribute.unique.update", schema_path=PART_NUMBER_UNIQUE_PATH, error="Database error"
            )
        ],
        conflicted_fields=frozenset(),
    )
    harness = build_harness(plan, constraint_validator=RecordingConstraints(result=constraints))

    with pytest.raises(
        MergeConstraintsViolatedError, match=r"^Cannot merge because data constraints failed\."
    ) as raised:
        await harness.check()

    assert writes_after_the_deletion(harness) == refused_application_calls(harness, error=raised.value.message)
    assert raised.value.message == f"Cannot merge because data constraints failed. {DETAILS_SAVED}"
    (validation,) = harness.stored_result().data_validations
    assert (validation.result, validation.error) == (SchemaChangeValidationResult.ERROR, None)


def duplicate_part_number() -> MergeConstraintValidationResult:
    return build_merge_constraint_result(
        responses=[
            SchemaValidatorPathResponseData(
                constraint_name="attribute.unique.update",
                schema_path=PART_NUMBER_UNIQUE_PATH,
                violations=[
                    SchemaViolation(
                        node_id=ATLANTA_ID,
                        node_kind=DEVICE,
                        display_label="Atlanta",
                        full_display_label="Atlanta",
                        message="Duplicate part number PN-1",
                        detail="part_number='PN-1'",
                    )
                ],
            )
        ],
        conflicted_fields=frozenset(),
    )


@pytest.mark.parametrize("with_steps", [False, True])
@pytest.mark.parametrize("save_details", [False, True])
async def test_data_constraint_refusal_reports_whether_the_validation_was_saved(
    equivalence_base_schema: SchemaBranch, with_steps: bool, save_details: bool
) -> None:
    plan = build_merge_plan(base_schema=equivalence_base_schema, branch_changes=[[LABEL_HEIGHT]] if with_steps else [])
    harness = build_harness(plan, constraint_validator=RecordingConstraints(result=duplicate_part_number()))
    if not save_details:
        harness.result_store.error = SessionExpired("Expired")

    with pytest.raises(MergeConstraintsViolatedError) as raised:
        await harness.check()

    message = f"Cannot merge because data constraints failed. {DETAILS_SAVED if save_details else DETAILS_NOT_SAVED}"
    assert raised.value.message == message
    assert harness.order == [*VALIDATION_ORDER, CREATE_MERGE_APPLICATION, *RESULT_ORDER, CLOSE_MERGE_APPLICATION]
    assert writes_after_the_deletion(harness) == refused_application_calls(harness, error=message)
    if save_details:
        (validation,) = harness.stored_result().data_validations
        assert validation.result is SchemaChangeValidationResult.FAILED
        assert validation.failing_node_ids == (ATLANTA_ID,)
        assert validation.failing_node_details == ("part_number='PN-1'",)
    else:
        assert harness.result_store.writes == []


async def test_step_failure_precedes_a_data_violation_and_saves_both(equivalence_base_schema: SchemaBranch) -> None:
    harness = build_harness(
        build_merge_plan(base_schema=equivalence_base_schema, branch_changes=[[MAKE_PART_NUMBER_UNIQUE]]),
        outcomes={BRANCH_SCHEMA_CHANGE_ID: [PART_NUMBER_HAS_DUPLICATES]},
        constraint_validator=RecordingConstraints(result=duplicate_part_number()),
    )

    with pytest.raises(MergeSchemaChangesRefusedError) as raised:
        await harness.check()

    assert raised.value.message == FAILED_VALIDATION_REFUSAL
    records = harness.stored_result()
    (step,) = records.steps
    assert step.step.status is SchemaChangeStepStatus.WOULD_FAIL
    (validation,) = records.data_validations
    assert validation.failing_node_ids == (ATLANTA_ID,)


async def test_application_write_failure_preserves_the_constraint_error_and_saved_details(
    equivalence_base_schema: SchemaBranch,
) -> None:
    harness = build_harness(
        build_merge_plan(base_schema=equivalence_base_schema),
        constraint_validator=RecordingConstraints(result=duplicate_part_number()),
    )
    harness.store.create_error = ServiceUnavailable("Disconnected")

    with capture_logs() as logs, pytest.raises(MergeConstraintsViolatedError) as raised:
        await harness.check()

    assert raised.value.message == f"Cannot merge because data constraints failed. {DETAILS_SAVED}"
    assert [(entry["event"], entry["exc_info"]) for entry in logs] == [
        ("merge.schema_gate.refused_application_not_created", True)
    ]
    assert harness.order == [*VALIDATION_ORDER, CREATE_MERGE_APPLICATION, *RESULT_ORDER]
    (validation,) = harness.stored_result().data_validations
    assert validation.failing_node_ids == (ATLANTA_ID,)


async def test_application_close_failure_preserves_the_conflict(equivalence_base_schema: SchemaBranch) -> None:
    conflict = data_conflict()
    harness = build_harness(build_merge_plan(base_schema=equivalence_base_schema), conflict_error=conflict)
    harness.store.close_error = SessionExpired("Expired")

    with (
        capture_logs() as logs,
        pytest.raises(MergeConflictsUnresolvedError, match=rf"^{re.escape(CONFLICT_REFUSAL)}$") as raised,
    ):
        await harness.check()

    assert raised.value is conflict
    assert [(entry["event"], entry["exc_info"]) for entry in logs] == [
        ("merge.schema_gate.refused_application_not_closed", True)
    ]
    assert harness.order == [*READ_ORDER, CHECK_DATA_CONFLICTS, *REFUSAL_ORDER]
