"""What a rebase stores of its validations in its application, and the refusal that they give."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

import pytest
from neo4j.exceptions import SessionExpired
from structlog.testing import capture_logs

from infrahub.core.merge.constraints import MergeConstraintValidationResult
from infrahub.core.merge.operation_branches import OperationBranches
from infrahub.core.merge.schema_gate import MergeSchemaGate
from infrahub.core.rebase.refusals import (
    REBASE_DETAILS_NOT_SAVED_ADVICE,
    REBASE_REFUSED_BY_VALIDATIONS_ADVICE,
    refuse_rebase_for_data_constraints,
)
from infrahub.core.rebase.validation_recorder import RebaseValidationRecorder
from infrahub.core.schema_change.before_merge.models import BeforeMergeValidation
from infrahub.core.timestamp import Timestamp
from infrahub.core.validators.model import SchemaViolation
from infrahub.exceptions import MergeRefusedError, MergeSchemaChangesRefusedError
from tests.helpers.merge_application_doubles import (
    APPLICATION_ID,
    CLOSE_MERGE_APPLICATION,
    CREATE_FINAL_VALIDATION_RECORDS,
    CREATE_MERGE_APPLICATION,
    CREATE_STEP_VALIDATION_RECORDS,
    DELETE_UNAPPLIED_MERGE_APPLICATIONS,
    RecordingMergeApplicationStore,
)
from tests.unit.core.merge.helpers import (
    SERIAL_OPTIONAL_PATH,
    SERIAL_UNIQUE_PATH,
    FixedBeforeMergeCheck,
    FixedBeforeMergeReader,
    RecordingBeforeMergeStepValidator,
    RecordingDataConflictGate,
    build_merge_plan,
    errored_outcome,
    failed_outcome,
    passed_outcome,
)
from tests.unit.core.schema_change.before_merge.helpers import RecordingConstraints, build_reading
from tests.unit.core.schema_change.replay.helpers import ATTRIBUTES, set_element_property

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.replay.validation_runner import ValidationOutcome

DEVICE = "TestingDevice"
USER_ID = "4d0c7e2a-6b19-4f3e-8a52-c1d9e7f30b64"
REBASE_AT = Timestamp("2026-12-07T10:00:00.000000Z")
BRANCH_SCHEMA_CHANGE_ID = "schema-change-101"
STORE_VALIDATIONS = [CREATE_STEP_VALIDATION_RECORDS, CREATE_FINAL_VALIDATION_RECORDS]

LABEL_HEIGHT = set_element_property(
    kind=DEVICE, section=ATTRIBUTES, name="height", property_name="label", value="Rack units"
)
LABEL_WEIGHT = set_element_property(
    kind=DEVICE, section=ATTRIBUTES, name="weight", property_name="label", value="Kilos"
)
SERIAL_HAS_DUPLICATES = failed_outcome(constraint_name="attribute.unique.update", path=SERIAL_UNIQUE_PATH, total=2)
SERIAL_IS_SET = passed_outcome(constraint_name="attribute.optional.update", path=SERIAL_OPTIONAL_PATH)
SERIAL_NOT_CHECKED = errored_outcome(constraint_name="attribute.optional.update", path=SERIAL_OPTIONAL_PATH)
SERIAL_HAS_DUPLICATES_TEXT = (
    "The validation attribute.unique.update of the attribute 'serial' of 'InfraDevice' failed for 2 objects."
)
SERIAL_NOT_CHECKED_TEXT = (
    "The validation attribute.optional.update of the attribute 'serial' of 'InfraDevice' could not run."
)
FIX_THE_NODES = "Fix the objects that fail these validations, and rebase the branch again."
RUN_THE_VALIDATIONS_AGAIN = "Rebase the branch again to run the validations that could not run."


@dataclass(frozen=True)
class RebaseGate:
    """The gate of a rebase of a branch and a default branch that each made one schema change."""

    gate: MergeSchemaGate
    store: RecordingMergeApplicationStore

    async def check(self) -> None:
        await self.gate.check(merge_at=REBASE_AT, user_id=USER_ID)

    def stored_validations(self) -> tuple[object, object]:
        """Return the outcomes stored under the steps, by the ID of the step, and those stored under the application."""
        (steps,) = self.store.calls_of(CREATE_STEP_VALIDATION_RECORDS)
        (data,) = self.store.calls_of(CREATE_FINAL_VALIDATION_RECORDS)
        assert data["application_id"] == APPLICATION_ID
        return steps["validations"], data["validations"]


def build_gate(
    base_schema: SchemaBranch,
    *,
    step_outcomes: Mapping[str, Sequence[ValidationOutcome]],
    data_outcomes: tuple[ValidationOutcome, ...],
) -> RebaseGate:
    order: list[str] = []
    reading = build_reading(
        plan=build_merge_plan(
            base_schema=base_schema, default_branch_changes=[[LABEL_WEIGHT]], branch_changes=[[LABEL_HEIGHT]]
        )
    )
    store = RecordingMergeApplicationStore(order=[])
    return RebaseGate(
        gate=MergeSchemaGate(
            reader=FixedBeforeMergeReader(order=order, reading=reading),
            step_validator=RecordingBeforeMergeStepValidator(
                order=order,
                before_merge_check=FixedBeforeMergeCheck(order=order, outcomes=step_outcomes),
                constraint_validator=RecordingConstraints(
                    result=MergeConstraintValidationResult(
                        validations=data_outcomes,
                        violations=[
                            SchemaViolation(
                                node_id=node_id,
                                node_kind=DEVICE,
                                display_label=node_id,
                                full_display_label=node_id,
                                message="Duplicate serial",
                            )
                            for outcome in data_outcomes
                            for node_id in outcome.failing_node_ids
                        ],
                    )
                ),
            ),
            validation_recorder=RebaseValidationRecorder(records=store),
            conflict_gate=RecordingDataConflictGate(order=order),
            records=store,
            branches=OperationBranches(source=reading.default_branch, target=reading.branch),
            validations_advice=REBASE_REFUSED_BY_VALIDATIONS_ADVICE,
            details_not_saved_advice=REBASE_DETAILS_NOT_SAVED_ADVICE,
            data_constraints_refusal=refuse_rebase_for_data_constraints,
        ),
        store=store,
    )


async def test_accepted_rebase_stores_the_outcomes_of_each_step_and_of_the_data(
    equivalence_base_schema: SchemaBranch,
) -> None:
    rebase = build_gate(
        equivalence_base_schema,
        step_outcomes={BRANCH_SCHEMA_CHANGE_ID: [SERIAL_IS_SET]},
        data_outcomes=(SERIAL_IS_SET,),
    )

    await rebase.check()

    assert rebase.store.order == [DELETE_UNAPPLIED_MERGE_APPLICATIONS, CREATE_MERGE_APPLICATION, *STORE_VALIDATIONS]
    assert rebase.stored_validations() == ({"step-0": [], "step-1": [SERIAL_IS_SET]}, [SERIAL_IS_SET])


async def test_rebase_refused_by_a_step_stores_its_outcomes_before_its_application_is_closed(
    equivalence_base_schema: SchemaBranch,
) -> None:
    rebase = build_gate(
        equivalence_base_schema,
        step_outcomes={BRANCH_SCHEMA_CHANGE_ID: [SERIAL_HAS_DUPLICATES]},
        data_outcomes=(SERIAL_HAS_DUPLICATES,),
    )

    with pytest.raises(MergeSchemaChangesRefusedError) as raised:
        await rebase.check()

    assert raised.value.message == (
        f"Schema change 'schema_change_101' (version 101): {SERIAL_HAS_DUPLICATES_TEXT}\n"
        "Fix the objects that fail these validations, and rebase the branch again."
    )
    assert rebase.store.order == [
        DELETE_UNAPPLIED_MERGE_APPLICATIONS,
        CREATE_MERGE_APPLICATION,
        *STORE_VALIDATIONS,
        CLOSE_MERGE_APPLICATION,
    ]
    assert rebase.stored_validations() == ({"step-0": [], "step-1": [SERIAL_HAS_DUPLICATES]}, [SERIAL_HAS_DUPLICATES])


async def test_rebase_refused_by_a_step_whose_validation_could_not_run_does_not_tell_the_user_to_fix_nodes(
    equivalence_base_schema: SchemaBranch,
) -> None:
    rebase = build_gate(
        equivalence_base_schema,
        step_outcomes={BRANCH_SCHEMA_CHANGE_ID: [SERIAL_NOT_CHECKED]},
        data_outcomes=(SERIAL_IS_SET,),
    )

    with pytest.raises(MergeSchemaChangesRefusedError) as raised:
        await rebase.check()

    assert raised.value.message == (
        f"Schema change 'schema_change_101' (version 101): {SERIAL_NOT_CHECKED_TEXT}\n{RUN_THE_VALIDATIONS_AGAIN}"
    )


@dataclass(frozen=True)
class DataRefusalCase:
    name: str
    data_outcomes: tuple[ValidationOutcome, ...]
    refusal_lines: tuple[str, ...]
    """The lines after the first one."""


DATA_REFUSAL_CASES: list[DataRefusalCase] = [
    DataRefusalCase(
        name="failed",
        data_outcomes=(SERIAL_HAS_DUPLICATES, SERIAL_IS_SET),
        refusal_lines=(SERIAL_HAS_DUPLICATES_TEXT, FIX_THE_NODES),
    ),
    DataRefusalCase(
        name="could_not_run",
        data_outcomes=(SERIAL_IS_SET, SERIAL_NOT_CHECKED),
        refusal_lines=(SERIAL_NOT_CHECKED_TEXT, RUN_THE_VALIDATIONS_AGAIN),
    ),
    DataRefusalCase(
        name="failed_and_could_not_run",
        data_outcomes=(SERIAL_HAS_DUPLICATES, SERIAL_IS_SET, SERIAL_NOT_CHECKED),
        refusal_lines=(SERIAL_HAS_DUPLICATES_TEXT, SERIAL_NOT_CHECKED_TEXT, FIX_THE_NODES, RUN_THE_VALIDATIONS_AGAIN),
    ),
]


@pytest.mark.parametrize("case", DATA_REFUSAL_CASES, ids=lambda case: case.name)
def test_refusal_for_a_data_constraint_names_each_validation_that_did_not_pass_then_gives_the_advice_for_each_result(
    case: DataRefusalCase,
) -> None:
    refusal = refuse_rebase_for_data_constraints(validations=case.data_outcomes, has_stored_details=True)

    assert refusal.message.split("\n") == ["Cannot rebase because data constraints failed.", *case.refusal_lines]


async def test_rebase_refused_by_the_data_stores_its_outcomes_without_the_text_of_an_error(
    equivalence_base_schema: SchemaBranch,
) -> None:
    rebase = build_gate(
        equivalence_base_schema,
        step_outcomes={},
        data_outcomes=(SERIAL_HAS_DUPLICATES, SERIAL_IS_SET, SERIAL_NOT_CHECKED),
    )

    with pytest.raises(MergeRefusedError) as raised:
        await rebase.check()

    assert rebase.stored_validations() == (
        {"step-0": [], "step-1": []},
        [SERIAL_HAS_DUPLICATES, SERIAL_IS_SET, replace(SERIAL_NOT_CHECKED, error=None)],
    )
    (closing,) = rebase.store.calls_of(CLOSE_MERGE_APPLICATION)
    assert closing["error"] == raised.value.message


@pytest.mark.parametrize("failing_write", STORE_VALIDATIONS)
async def test_refusal_says_that_the_details_are_not_saved_when_a_write_fails(
    equivalence_base_schema: SchemaBranch, failing_write: str
) -> None:
    rebase = build_gate(equivalence_base_schema, step_outcomes={}, data_outcomes=(SERIAL_HAS_DUPLICATES,))
    if failing_write == CREATE_STEP_VALIDATION_RECORDS:
        rebase.store.step_validation_error = SessionExpired("Expired")
    else:
        rebase.store.final_validation_error = SessionExpired("Expired")

    with capture_logs() as logs, pytest.raises(MergeRefusedError) as raised:
        await rebase.check()

    assert raised.value.message.endswith(
        "and rebase the branch again.\nThe details could not be saved. Rebase the branch again to save them."
    )
    assert [entry["event"] for entry in logs] == ["rebase.validations_not_stored"]


async def test_rebase_without_an_application_stores_nothing(equivalence_base_schema: SchemaBranch) -> None:
    store = RecordingMergeApplicationStore(order=[])

    is_stored = await RebaseValidationRecorder(records=store).record(
        reading=build_reading(plan=build_merge_plan(base_schema=equivalence_base_schema)),
        validation=BeforeMergeValidation(steps=(), constraint_result=MergeConstraintValidationResult()),
        application=None,
        user_id=USER_ID,
    )

    assert is_stored is False
    assert store.calls == []
