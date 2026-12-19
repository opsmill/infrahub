from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from infrahub.core.merge.constraints import MergeConstraintValidationResult
from infrahub.core.schema_change.before_merge.models import (
    BeforeMergeMigrationCounts,
    BeforeMergeResult,
    BeforeMergeValidation,
)
from tests.unit.core.merge.helpers import SERIAL_UNIQUE_PATH, build_merge_plan, failed_outcome
from tests.unit.core.schema_change.before_merge.helpers import build_reading

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch


def result_with_data_validation(*, branch: Branch, schema: SchemaBranch) -> BeforeMergeResult:
    reading = build_reading(plan=build_merge_plan(base_schema=schema))
    outcome = failed_outcome(constraint_name="attribute.unique.update", path=SERIAL_UNIQUE_PATH, total=1)
    return BeforeMergeResult(
        reading=replace(reading, source_branch=branch),
        validation=BeforeMergeValidation(
            steps=(), constraint_result=MergeConstraintValidationResult(validations=(outcome,))
        ),
        counts=BeforeMergeMigrationCounts(by_step=()),
    )
