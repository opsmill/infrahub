from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

import pytest

from infrahub.core.merge.constraints import MergeConstraintValidationResult
from infrahub.core.schema_change.before_merge.models import (
    BeforeMergeMigrationCounts,
    BeforeMergeResult,
    BeforeMergeStepValidation,
    BeforeMergeValidation,
)
from infrahub.core.schema_change.enums import SchemaChangeStepStatus
from tests.unit.core.merge.helpers import (
    SERIAL_UNIQUE_PATH,
    build_merge_plan,
    errored_outcome,
    failed_outcome,
    passed_outcome,
    planned_step,
)
from tests.unit.core.schema_change.before_merge.helpers import build_reading

if TYPE_CHECKING:
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.replay.validation_runner import ValidationOutcome


@dataclass(frozen=True)
class RefusalCase:
    name: str
    expected: bool
    refusals: tuple[str, ...] = ()
    status: SchemaChangeStepStatus | None = None
    validations: tuple[ValidationOutcome, ...] = ()
    data_validations: tuple[ValidationOutcome, ...] = ()


PASSED = passed_outcome(constraint_name="attribute.unique.update", path=SERIAL_UNIQUE_PATH)
FAILED = failed_outcome(constraint_name="attribute.unique.update", path=SERIAL_UNIQUE_PATH, total=1)
ERROR = errored_outcome(constraint_name="attribute.unique.update", path=SERIAL_UNIQUE_PATH)
REFUSAL_CASES: list[RefusalCase] = [
    RefusalCase(name="nothing_to_check", expected=False),
    RefusalCase(
        name="all_passed",
        status=SchemaChangeStepStatus.PASSES,
        validations=(PASSED,),
        data_validations=(PASSED,),
        expected=False,
    ),
    RefusalCase(name="staged_change", refusals=("A schema change is staged.",), expected=True),
    RefusalCase(name="conflicting_step", status=SchemaChangeStepStatus.CONFLICT, expected=True),
    RefusalCase(
        name="failed_step_validation", status=SchemaChangeStepStatus.WOULD_FAIL, validations=(FAILED,), expected=True
    ),
    RefusalCase(name="failed_data_validation", data_validations=(FAILED,), expected=True),
    RefusalCase(name="data_validation_error", data_validations=(ERROR,), expected=True),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in REFUSAL_CASES])
def test_result_is_refused(case: RefusalCase, equivalence_base_schema: SchemaBranch) -> None:
    plan = build_merge_plan(base_schema=equivalence_base_schema)
    steps = ()
    if case.status is not None:
        step = planned_step(
            schema_change_id="change",
            version=1,
            summary="Require unique serials",
            refusal="Conflicting rename" if case.status is SchemaChangeStepStatus.CONFLICT else None,
        )
        plan = replace(plan, plan=replace(plan.plan, branch_on_default=(step,)))
        steps = (
            BeforeMergeStepValidation(step=step, status=case.status, validations=case.validations, target_version=None),
        )
    result = BeforeMergeResult(
        reading=replace(build_reading(plan=plan), refusals=case.refusals),
        validation=BeforeMergeValidation(
            steps=steps, constraint_result=MergeConstraintValidationResult(validations=case.data_validations)
        ),
        counts=BeforeMergeMigrationCounts(by_step=tuple(() for _ in steps)),
    )

    assert result.is_refused is case.expected


def test_step_without_an_operation_cannot_receive_a_target_version() -> None:
    step = planned_step(schema_change_id="change", version=1, summary="Remove an attribute")

    with pytest.raises(ValueError, match=r"^A step that applies no operation cannot hold a target version$"):
        BeforeMergeStepValidation(step=step, status=SchemaChangeStepStatus.PASSES, validations=(), target_version=2)
