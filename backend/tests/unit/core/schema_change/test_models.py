from __future__ import annotations

from dataclasses import dataclass

import pytest

from infrahub.core.constants import SchemaPathType
from infrahub.core.migrations.shared import MigrationKindCount
from infrahub.core.models import SchemaDiff
from infrahub.core.schema_change.enums import (
    SchemaChangeImpactStatus,
    SchemaChangeImpactType,
    SchemaChangeInvalidOperationReason,
    SchemaChangeMigrationCountUnknownReason,
    SchemaChangeMigrationStatus,
)
from infrahub.core.schema_change.models import SchemaChangeImpact, SchemaChangeMigration, StagedOperationProblem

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


CALCULATED_SCHEMA_HASH = "8f2c1d4e6a7b9c0d1e2f3a4b5c6d7e8f"
OTHER_SCHEMA_HASH = "0f1e2d3c4b5a69788796a5b4c3d2e1f0"
CALCULATED_BRANCHED_FROM = "2026-12-01T08:00:00.000000Z"


@dataclass(frozen=True)
class OutOfDateCase:
    name: str
    status: SchemaChangeImpactStatus
    schema_hash: str
    branched_from: str
    expected: bool | None


OUT_OF_DATE_CASES: list[OutOfDateCase] = [
    OutOfDateCase(
        name="branch_as_the_calculation_read_it",
        status=SchemaChangeImpactStatus.DONE,
        schema_hash=CALCULATED_SCHEMA_HASH,
        branched_from=CALCULATED_BRANCHED_FROM,
        expected=False,
    ),
    OutOfDateCase(
        name="same_branched_from_written_with_an_offset",
        status=SchemaChangeImpactStatus.DONE,
        schema_hash=CALCULATED_SCHEMA_HASH,
        branched_from="2026-12-01T09:00:00.000000+01:00",
        expected=False,
    ),
    OutOfDateCase(
        name="schema_hash_changed",
        status=SchemaChangeImpactStatus.DONE,
        schema_hash=OTHER_SCHEMA_HASH,
        branched_from=CALCULATED_BRANCHED_FROM,
        expected=True,
    ),
    OutOfDateCase(
        name="branched_from_changed",
        status=SchemaChangeImpactStatus.DONE,
        schema_hash=CALCULATED_SCHEMA_HASH,
        branched_from="2026-12-02T08:00:00.000000Z",
        expected=True,
    ),
    OutOfDateCase(
        name="running_impact",
        status=SchemaChangeImpactStatus.RUNNING,
        schema_hash=OTHER_SCHEMA_HASH,
        branched_from=CALCULATED_BRANCHED_FROM,
        expected=None,
    ),
    OutOfDateCase(
        name="failed_impact",
        status=SchemaChangeImpactStatus.FAILED,
        schema_hash=OTHER_SCHEMA_HASH,
        branched_from=CALCULATED_BRANCHED_FROM,
        expected=None,
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in OUT_OF_DATE_CASES])
def test_impact_is_out_of_date_when_the_schema_hash_or_the_branched_from_of_its_branch_differs_from_the_calculation(
    case: OutOfDateCase,
) -> None:
    is_done = case.status is SchemaChangeImpactStatus.DONE
    impact = SchemaChangeImpact(
        uuid="18a2cd60-2222-4a6b-9c3d-2e4f6a8b0c1d",
        impact_type=SchemaChangeImpactType.STAGED,
        branch="branch-1",
        status=case.status,
        calculated_at="2026-12-07T10:00:00.000000Z",
        calculated_by="a1b2c3d4-0000-4000-8000-000000000001",
        resolutions_hash="d41d8cd98f00b204e9800998ecf8427e",
        refusals=(),
        branched_from=CALCULATED_BRANCHED_FROM if is_done else None,
        schema_hash=CALCULATED_SCHEMA_HASH if is_done else None,
    )

    out_of_date = impact.is_out_of_date(schema_hash=case.schema_hash, branched_from=case.branched_from)

    assert out_of_date is case.expected


def test_migration_record_with_a_count_and_a_reason_is_refused() -> None:
    with pytest.raises(ValueError, match=r"^A migration that was not counted holds no count$"):
        SchemaChangeMigration(
            uuid="2c4e6a8b-4444-4c1d-9e2f-3a5b7c9d1e0f",
            position=0,
            migration_name="attribute.unique.update",
            path_type=SchemaPathType.ATTRIBUTE,
            schema_kind="DcimDevice",
            field_name="serial",
            property_name="unique",
            status=SchemaChangeMigrationStatus.PLANNED,
            created_at="2026-12-07T10:00:00.000000Z",
            updated_at="2026-12-07T10:00:00.000000Z",
            kind_counts=(MigrationKindCount(kind="ProfileDcimDevice", node_count=3, deleted_count=0),),
            kind_counts_unknown_reason=SchemaChangeMigrationCountUnknownReason.KIND_REMOVED,
        )
