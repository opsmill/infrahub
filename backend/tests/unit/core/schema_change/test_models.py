from __future__ import annotations

from dataclasses import dataclass

import pytest

from infrahub.core.models import SchemaDiff
from infrahub.core.schema_change.enums import (
    SchemaChangeImpactStatus,
    SchemaChangeImpactType,
    SchemaChangeInvalidOperationReason,
)
from infrahub.core.schema_change.models import SchemaChangeImpact, StagedOperationProblem

INVALID_OPERATIONS = (
    StagedOperationProblem(position=0, reason=SchemaChangeInvalidOperationReason.ELEMENT_REMOVED, current_value=None),
)
SCHEMA_ERROR = "The kind TestCar has no attribute named colour"


@dataclass(frozen=True)
class ImpossibleImpactCase:
    name: str
    status: SchemaChangeImpactStatus
    error: str
    branched_from: str | None = None
    schema_hash: str | None = None
    schema_diff: SchemaDiff | None = None
    invalid_operations: tuple[StagedOperationProblem, ...] = ()
    schema_error: str | None = None


IMPOSSIBLE_IMPACT_CASES = [
    ImpossibleImpactCase(
        name="running_with_a_branched_from",
        status=SchemaChangeImpactStatus.RUNNING,
        branched_from="2026-11-17T08:00:00.000000Z",
        error=r"^A running impact holds no branched_from, no schema hash and no schema diff$",
    ),
    ImpossibleImpactCase(
        name="running_with_a_schema_hash",
        status=SchemaChangeImpactStatus.RUNNING,
        schema_hash="0f343b0931126a20f133d67c2b018a3b",
        error=r"^A running impact holds no branched_from, no schema hash and no schema diff$",
    ),
    ImpossibleImpactCase(
        name="running_with_a_schema_diff",
        status=SchemaChangeImpactStatus.RUNNING,
        schema_diff=SchemaDiff(),
        error=r"^A running impact holds no branched_from, no schema hash and no schema diff$",
    ),
    ImpossibleImpactCase(
        name="failed_with_a_schema_diff",
        status=SchemaChangeImpactStatus.FAILED,
        schema_diff=SchemaDiff(),
        error=r"^A failed impact holds no schema diff$",
    ),
    ImpossibleImpactCase(
        name="schema_diff_with_invalid_operations",
        status=SchemaChangeImpactStatus.DONE,
        schema_diff=SchemaDiff(),
        invalid_operations=INVALID_OPERATIONS,
        error=r"^An impact holds no schema diff together with invalid operations or a schema error$",
    ),
    ImpossibleImpactCase(
        name="schema_diff_with_a_schema_error",
        status=SchemaChangeImpactStatus.DONE,
        schema_diff=SchemaDiff(),
        schema_error=SCHEMA_ERROR,
        error=r"^An impact holds no schema diff together with invalid operations or a schema error$",
    ),
    ImpossibleImpactCase(
        name="schema_error_with_invalid_operations",
        status=SchemaChangeImpactStatus.DONE,
        schema_error=SCHEMA_ERROR,
        invalid_operations=INVALID_OPERATIONS,
        error=r"^An impact holds no schema error together with invalid operations$",
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in IMPOSSIBLE_IMPACT_CASES])
def test_impact_with_fields_that_no_calculation_produces_together_is_refused(test_case: ImpossibleImpactCase) -> None:
    with pytest.raises(ValueError, match=test_case.error):
        SchemaChangeImpact(
            uuid="18a2cd5c-3f0b-4c41-9d3e-6a1d7c2b9e10",
            impact_type=SchemaChangeImpactType.STAGED,
            branch="branch1",
            status=test_case.status,
            calculated_at="2026-11-18T10:00:00.000000Z",
            calculated_by="a1b2c3d4-0000-4000-8000-000000000001",
            resolutions_hash="d41d8cd98f00b204e9800998ecf8427e",
            refusals=(),
            branched_from=test_case.branched_from,
            schema_hash=test_case.schema_hash,
            schema_diff=test_case.schema_diff,
            invalid_operations=test_case.invalid_operations,
            schema_error=test_case.schema_error,
        )
