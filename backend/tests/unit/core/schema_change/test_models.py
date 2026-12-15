from __future__ import annotations

from dataclasses import dataclass

import pytest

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


BRANCHED_FROM = "2026-11-17T08:00:00.000000Z"
SCHEMA_HASH = "0f343b0931126a20f133d67c2b018a3b"
CALCULATION_ERROR = "The calculation of the impact stopped"
RUNNING_ERROR = r"^A running impact holds no branched_from, schema hash, invalid operations, schema error or error$"
DONE_WITHOUT_CALCULATION_ERROR = r"^A done impact holds a branched_from and a schema hash$"
DONE_WITH_ERROR_ERROR = r"^A done impact holds no error$"
FAILED_WITHOUT_ERROR_ERROR = r"^A failed impact holds an error$"
FAILED_WITH_CALCULATION_ERROR = (
    r"^A failed impact holds no branched_from, schema hash, invalid operations or schema error$"
)


@dataclass(frozen=True)
class ImpactFieldsCase:
    name: str
    status: SchemaChangeImpactStatus
    branched_from: str | None = None
    schema_hash: str | None = None
    invalid_operations: tuple[StagedOperationProblem, ...] = ()
    schema_error: str | None = None
    error: str | None = None


@dataclass(frozen=True)
class ImpossibleImpactCase(ImpactFieldsCase):
    message: str = ""


def _build_impact(test_case: ImpactFieldsCase) -> SchemaChangeImpact:
    return SchemaChangeImpact(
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
        invalid_operations=test_case.invalid_operations,
        schema_error=test_case.schema_error,
        error=test_case.error,
    )


POSSIBLE_IMPACT_CASES = [
    ImpactFieldsCase(name="running_with_no_field_of_a_calculation", status=SchemaChangeImpactStatus.RUNNING),
    ImpactFieldsCase(
        name="done_with_a_built_impact",
        status=SchemaChangeImpactStatus.DONE,
        branched_from=BRANCHED_FROM,
        schema_hash=SCHEMA_HASH,
    ),
    ImpactFieldsCase(
        name="done_with_invalid_operations",
        status=SchemaChangeImpactStatus.DONE,
        branched_from=BRANCHED_FROM,
        schema_hash=SCHEMA_HASH,
        invalid_operations=INVALID_OPERATIONS,
    ),
    ImpactFieldsCase(
        name="done_with_a_schema_error",
        status=SchemaChangeImpactStatus.DONE,
        branched_from=BRANCHED_FROM,
        schema_hash=SCHEMA_HASH,
        schema_error=SCHEMA_ERROR,
    ),
    ImpactFieldsCase(name="failed_with_an_error", status=SchemaChangeImpactStatus.FAILED, error=CALCULATION_ERROR),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in POSSIBLE_IMPACT_CASES])
def test_impact_with_the_fields_that_a_write_of_its_status_produces_is_built(test_case: ImpactFieldsCase) -> None:
    impact = _build_impact(test_case=test_case)

    assert (impact.status, impact.error, impact.schema_error) == (
        test_case.status,
        test_case.error,
        test_case.schema_error,
    )


IMPOSSIBLE_IMPACT_CASES = [
    ImpossibleImpactCase(
        name="running_with_a_branched_from",
        status=SchemaChangeImpactStatus.RUNNING,
        branched_from=BRANCHED_FROM,
        message=RUNNING_ERROR,
    ),
    ImpossibleImpactCase(
        name="running_with_a_schema_hash",
        status=SchemaChangeImpactStatus.RUNNING,
        schema_hash=SCHEMA_HASH,
        message=RUNNING_ERROR,
    ),
    ImpossibleImpactCase(
        name="running_with_invalid_operations",
        status=SchemaChangeImpactStatus.RUNNING,
        invalid_operations=INVALID_OPERATIONS,
        message=RUNNING_ERROR,
    ),
    ImpossibleImpactCase(
        name="running_with_a_schema_error",
        status=SchemaChangeImpactStatus.RUNNING,
        schema_error=SCHEMA_ERROR,
        message=RUNNING_ERROR,
    ),
    ImpossibleImpactCase(
        name="running_with_an_error",
        status=SchemaChangeImpactStatus.RUNNING,
        error=CALCULATION_ERROR,
        message=RUNNING_ERROR,
    ),
    ImpossibleImpactCase(
        name="done_without_a_branched_from",
        status=SchemaChangeImpactStatus.DONE,
        schema_hash=SCHEMA_HASH,
        message=DONE_WITHOUT_CALCULATION_ERROR,
    ),
    ImpossibleImpactCase(
        name="done_without_a_schema_hash",
        status=SchemaChangeImpactStatus.DONE,
        branched_from=BRANCHED_FROM,
        message=DONE_WITHOUT_CALCULATION_ERROR,
    ),
    ImpossibleImpactCase(
        name="done_with_an_error",
        status=SchemaChangeImpactStatus.DONE,
        branched_from=BRANCHED_FROM,
        schema_hash=SCHEMA_HASH,
        error=CALCULATION_ERROR,
        message=DONE_WITH_ERROR_ERROR,
    ),
    ImpossibleImpactCase(
        name="failed_without_an_error",
        status=SchemaChangeImpactStatus.FAILED,
        message=FAILED_WITHOUT_ERROR_ERROR,
    ),
    ImpossibleImpactCase(
        name="failed_with_a_branched_from",
        status=SchemaChangeImpactStatus.FAILED,
        error=CALCULATION_ERROR,
        branched_from=BRANCHED_FROM,
        message=FAILED_WITH_CALCULATION_ERROR,
    ),
    ImpossibleImpactCase(
        name="failed_with_a_schema_hash",
        status=SchemaChangeImpactStatus.FAILED,
        error=CALCULATION_ERROR,
        schema_hash=SCHEMA_HASH,
        message=FAILED_WITH_CALCULATION_ERROR,
    ),
    ImpossibleImpactCase(
        name="failed_with_invalid_operations",
        status=SchemaChangeImpactStatus.FAILED,
        error=CALCULATION_ERROR,
        invalid_operations=INVALID_OPERATIONS,
        message=FAILED_WITH_CALCULATION_ERROR,
    ),
    ImpossibleImpactCase(
        name="failed_with_a_schema_error",
        status=SchemaChangeImpactStatus.FAILED,
        error=CALCULATION_ERROR,
        schema_error=SCHEMA_ERROR,
        message=FAILED_WITH_CALCULATION_ERROR,
    ),
    ImpossibleImpactCase(
        name="done_with_a_schema_error_and_invalid_operations",
        status=SchemaChangeImpactStatus.DONE,
        branched_from=BRANCHED_FROM,
        schema_hash=SCHEMA_HASH,
        schema_error=SCHEMA_ERROR,
        invalid_operations=INVALID_OPERATIONS,
        message=r"^An impact holds no schema error together with invalid operations$",
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in IMPOSSIBLE_IMPACT_CASES])
def test_impact_with_fields_that_no_write_of_its_status_produces_is_refused(test_case: ImpossibleImpactCase) -> None:
    with pytest.raises(ValueError, match=test_case.message):
        _build_impact(test_case=test_case)
