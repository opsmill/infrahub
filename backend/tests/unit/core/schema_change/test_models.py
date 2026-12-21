from __future__ import annotations

from dataclasses import dataclass, replace

import pytest

from infrahub.core.constants import SchemaPathType
from infrahub.core.migrations.query.selection import MigrationKindCount
from infrahub.core.schema_change.enums import (
    SchemaChangeImpactStatus,
    SchemaChangeImpactType,
    SchemaChangeInvalidOperationReason,
    SchemaChangeMigrationCountUnknownReason,
    SchemaChangeMigrationStatus,
    SchemaChangeStepDirection,
    SchemaChangeStepStatus,
)
from infrahub.core.schema_change.models import (
    SchemaChangeImpact,
    SchemaChangeMigration,
    SchemaChangeStep,
    StagedOperationProblem,
)

INVALID_OPERATIONS = (
    StagedOperationProblem(position=0, reason=SchemaChangeInvalidOperationReason.ELEMENT_REMOVED, current_value=None),
)
SCHEMA_ERROR = "The kind TestCar has no attribute named colour"


BRANCHED_FROM = "2026-11-17T08:00:00.000000Z"
SCHEMA_HASH = "0f343b0931126a20f133d67c2b018a3b"
DEFAULT_SCHEMA_HASH = "d1f194fa15779a456d2bf57051a59d07"
RESOLUTIONS_HASH = "d41d8cd98f00b204e9800998ecf8427e"
STAGE = "Reading the branch and its schema"
CALCULATION_ERROR = "The calculation of the impact stopped"
RUNNING_ERROR = (
    r"^A running impact holds no branched_from, schema hash, default branch schema hash, "
    r"branch version, default branch version, staged schema change ID, "
    r"invalid operations, schema error or error$"
)
DONE_WITHOUT_CALCULATION_ERROR = r"^A done impact holds a branched_from and a schema hash$"
DONE_WITH_ERROR_ERROR = r"^A done impact holds no error$"
FAILED_WITHOUT_ERROR_ERROR = r"^A failed impact holds an error$"
FAILED_WITH_CALCULATION_ERROR = (
    r"^A failed impact holds no branched_from, schema hash, default branch schema hash, "
    r"branch version, default branch version, staged schema change ID, "
    r"invalid operations or schema error$"
)


@dataclass(frozen=True)
class ImpactFieldsCase:
    name: str
    status: SchemaChangeImpactStatus
    impact_type: SchemaChangeImpactType = SchemaChangeImpactType.STAGED
    stage: str | None = None
    branched_from: str | None = None
    schema_hash: str | None = None
    branch_version: int | None = None
    default_branch_version: int | None = None
    default_branch_schema_hash: str | None = None
    staged_schema_change_id: str | None = None
    invalid_operations: tuple[StagedOperationProblem, ...] = ()
    schema_error: str | None = None
    error: str | None = None


@dataclass(frozen=True, kw_only=True)
class ImpossibleImpactCase(ImpactFieldsCase):
    message: str


def _build_impact(test_case: ImpactFieldsCase) -> SchemaChangeImpact:
    return SchemaChangeImpact(
        uuid="18a2cd5c-3f0b-4c41-9d3e-6a1d7c2b9e10",
        impact_type=test_case.impact_type,
        branch="branch1",
        status=test_case.status,
        stage=test_case.stage,
        calculated_at="2026-11-18T10:00:00.000000Z",
        calculated_by="a1b2c3d4-0000-4000-8000-000000000001",
        resolutions_hash=RESOLUTIONS_HASH,
        refusals=(),
        branched_from=test_case.branched_from,
        schema_hash=test_case.schema_hash,
        branch_version=test_case.branch_version,
        default_branch_version=test_case.default_branch_version,
        default_branch_schema_hash=test_case.default_branch_schema_hash,
        staged_schema_change_id=test_case.staged_schema_change_id,
        invalid_operations=test_case.invalid_operations,
        schema_error=test_case.schema_error,
        error=test_case.error,
    )


POSSIBLE_IMPACT_CASES: list[ImpactFieldsCase] = [
    ImpactFieldsCase(name="waiting_with_no_field_of_a_calculation", status=SchemaChangeImpactStatus.WAITING),
    ImpactFieldsCase(name="running_with_a_stage", status=SchemaChangeImpactStatus.RUNNING, stage=STAGE),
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


IMPOSSIBLE_IMPACT_CASES: list[ImpossibleImpactCase] = [
    ImpossibleImpactCase(
        name="done_with_a_stage",
        status=SchemaChangeImpactStatus.DONE,
        stage=STAGE,
        branched_from=BRANCHED_FROM,
        schema_hash=SCHEMA_HASH,
        message=r"^Only a running impact can have a stage$",
    ),
    ImpossibleImpactCase(
        name="failed_with_a_stage",
        status=SchemaChangeImpactStatus.FAILED,
        impact_type=SchemaChangeImpactType.BEFORE_MERGE,
        stage=STAGE,
        error=CALCULATION_ERROR,
        message=r"^Only a running impact can have a stage$",
    ),
    ImpossibleImpactCase(
        name="before_merge_without_branched_from",
        status=SchemaChangeImpactStatus.DONE,
        impact_type=SchemaChangeImpactType.BEFORE_MERGE,
        schema_hash=SCHEMA_HASH,
        default_branch_schema_hash=DEFAULT_SCHEMA_HASH,
        message=DONE_WITHOUT_CALCULATION_ERROR,
    ),
    ImpossibleImpactCase(
        name="before_merge_without_branch_schema_hash",
        status=SchemaChangeImpactStatus.DONE,
        impact_type=SchemaChangeImpactType.BEFORE_MERGE,
        branched_from=BRANCHED_FROM,
        default_branch_schema_hash=DEFAULT_SCHEMA_HASH,
        message=DONE_WITHOUT_CALCULATION_ERROR,
    ),
    ImpossibleImpactCase(
        name="before_merge_without_default_branch_schema_hash",
        status=SchemaChangeImpactStatus.DONE,
        impact_type=SchemaChangeImpactType.BEFORE_MERGE,
        branched_from=BRANCHED_FROM,
        schema_hash=SCHEMA_HASH,
        message=r"^A done before-merge impact requires the default branch schema hash$",
    ),
    ImpossibleImpactCase(
        name="before_merge_with_invalid_operations",
        status=SchemaChangeImpactStatus.DONE,
        impact_type=SchemaChangeImpactType.BEFORE_MERGE,
        branched_from=BRANCHED_FROM,
        schema_hash=SCHEMA_HASH,
        default_branch_schema_hash=DEFAULT_SCHEMA_HASH,
        invalid_operations=INVALID_OPERATIONS,
        message=r"^A before-merge impact holds no invalid operations or schema error$",
    ),
    ImpossibleImpactCase(
        name="before_merge_with_schema_error",
        status=SchemaChangeImpactStatus.DONE,
        impact_type=SchemaChangeImpactType.BEFORE_MERGE,
        branched_from=BRANCHED_FROM,
        schema_hash=SCHEMA_HASH,
        default_branch_schema_hash=DEFAULT_SCHEMA_HASH,
        schema_error=SCHEMA_ERROR,
        message=r"^A before-merge impact holds no invalid operations or schema error$",
    ),
    ImpossibleImpactCase(
        name="waiting_with_a_stage",
        status=SchemaChangeImpactStatus.WAITING,
        stage=STAGE,
        message=r"^Only a running impact can have a stage$",
    ),
    ImpossibleImpactCase(
        name="waiting_with_a_schema_hash",
        status=SchemaChangeImpactStatus.WAITING,
        schema_hash=SCHEMA_HASH,
        message=(
            r"^A waiting impact holds no branched_from, schema hash, default branch schema hash, "
            r"branch version, default branch version, staged schema change ID, "
            r"invalid operations, schema error or error$"
        ),
    ),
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
        name="running_with_branch_version",
        status=SchemaChangeImpactStatus.RUNNING,
        impact_type=SchemaChangeImpactType.BEFORE_MERGE,
        branch_version=1,
        message=RUNNING_ERROR,
    ),
    ImpossibleImpactCase(
        name="running_with_default_branch_version",
        status=SchemaChangeImpactStatus.RUNNING,
        impact_type=SchemaChangeImpactType.BEFORE_MERGE,
        default_branch_version=1,
        message=RUNNING_ERROR,
    ),
    ImpossibleImpactCase(
        name="running_with_default_branch_schema_hash",
        status=SchemaChangeImpactStatus.RUNNING,
        impact_type=SchemaChangeImpactType.BEFORE_MERGE,
        default_branch_schema_hash=DEFAULT_SCHEMA_HASH,
        message=RUNNING_ERROR,
    ),
    ImpossibleImpactCase(
        name="running_with_staged_schema_change_id",
        status=SchemaChangeImpactStatus.RUNNING,
        impact_type=SchemaChangeImpactType.BEFORE_MERGE,
        staged_schema_change_id="staged-change",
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
        name="failed_with_branch_version",
        status=SchemaChangeImpactStatus.FAILED,
        impact_type=SchemaChangeImpactType.BEFORE_MERGE,
        error=CALCULATION_ERROR,
        branch_version=1,
        message=FAILED_WITH_CALCULATION_ERROR,
    ),
    ImpossibleImpactCase(
        name="failed_with_default_branch_version",
        status=SchemaChangeImpactStatus.FAILED,
        impact_type=SchemaChangeImpactType.BEFORE_MERGE,
        error=CALCULATION_ERROR,
        default_branch_version=1,
        message=FAILED_WITH_CALCULATION_ERROR,
    ),
    ImpossibleImpactCase(
        name="failed_with_default_branch_schema_hash",
        status=SchemaChangeImpactStatus.FAILED,
        impact_type=SchemaChangeImpactType.BEFORE_MERGE,
        error=CALCULATION_ERROR,
        default_branch_schema_hash=DEFAULT_SCHEMA_HASH,
        message=FAILED_WITH_CALCULATION_ERROR,
    ),
    ImpossibleImpactCase(
        name="failed_with_staged_schema_change_id",
        status=SchemaChangeImpactStatus.FAILED,
        impact_type=SchemaChangeImpactType.BEFORE_MERGE,
        error=CALCULATION_ERROR,
        staged_schema_change_id="staged-change",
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


@dataclass(frozen=True)
class InvalidTargetVersionCase:
    name: str
    direction: SchemaChangeStepDirection
    status: SchemaChangeStepStatus


INVALID_TARGET_VERSION_CASES: list[InvalidTargetVersionCase] = [
    InvalidTargetVersionCase(
        name="direct",
        direction=SchemaChangeStepDirection.DIRECT,
        status=SchemaChangeStepStatus.PASSES,
    ),
    InvalidTargetVersionCase(
        name="default_on_branch",
        direction=SchemaChangeStepDirection.DEFAULT_ON_BRANCH,
        status=SchemaChangeStepStatus.PASSES,
    ),
    *[
        InvalidTargetVersionCase(
            name=status.value,
            direction=SchemaChangeStepDirection.BRANCH_ON_DEFAULT,
            status=status,
        )
        for status in SchemaChangeStepStatus
        if status not in {SchemaChangeStepStatus.PASSES, SchemaChangeStepStatus.WOULD_FAIL}
    ],
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in INVALID_TARGET_VERSION_CASES])
def test_target_version_requires_a_checked_step_applied_to_the_default_branch(
    test_case: InvalidTargetVersionCase,
) -> None:
    with pytest.raises(ValueError, match=r"^Only a checked branch_on_default step can hold a target version$"):
        SchemaChangeStep(
            uuid="step",
            position=0,
            direction=test_case.direction,
            status=test_case.status,
            summary="Require device serial",
            source_schema_change_id="change",
            left_out_operations=(),
            created_at=BRANCHED_FROM,
            updated_at=BRANCHED_FROM,
            target_version=2,
        )


def _build_planned_migration(kind_counts: tuple[MigrationKindCount, ...]) -> SchemaChangeMigration:
    return SchemaChangeMigration(
        uuid="06a4d1c2-7b3e-4f5a-9c8d-2e1f0a9b8c7d",
        position=0,
        migration_name="attribute.unique.update",
        path_type=SchemaPathType.ATTRIBUTE,
        schema_kind="DcimDevice",
        field_name="serial",
        property_name="unique",
        status=SchemaChangeMigrationStatus.PLANNED,
        created_at="2026-11-18T10:00:00.000000Z",
        updated_at="2026-11-18T10:00:00.000000Z",
        kind_counts=kind_counts,
    )


def test_migration_with_counts_in_increasing_order_of_kind_is_built() -> None:
    kind_counts = (
        MigrationKindCount(kind="ProfileDcimDevice", node_count=3, deleted_count=0),
        MigrationKindCount(kind="TemplateDcimDevice", node_count=2, deleted_count=2),
    )

    assert _build_planned_migration(kind_counts=kind_counts).kind_counts == kind_counts


@dataclass(frozen=True)
class UnorderedKindCountsCase:
    name: str
    kind_counts: tuple[MigrationKindCount, ...]


UNORDERED_KIND_COUNTS_CASES: list[UnorderedKindCountsCase] = [
    UnorderedKindCountsCase(
        name="counts_in_decreasing_order_of_kind",
        kind_counts=(
            MigrationKindCount(kind="TemplateDcimDevice", node_count=2, deleted_count=2),
            MigrationKindCount(kind="ProfileDcimDevice", node_count=3, deleted_count=0),
        ),
    ),
    UnorderedKindCountsCase(
        name="kind_counted_twice",
        kind_counts=(
            MigrationKindCount(kind="ProfileDcimDevice", node_count=3, deleted_count=0),
            MigrationKindCount(kind="ProfileDcimDevice", node_count=2, deleted_count=2),
        ),
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in UNORDERED_KIND_COUNTS_CASES])
def test_migration_with_counts_not_in_increasing_order_of_kind_is_refused(test_case: UnorderedKindCountsCase) -> None:
    with pytest.raises(ValueError, match=r"^The counts by kind of a SchemaChangeMigration are not ordered by kind$"):
        _build_planned_migration(kind_counts=test_case.kind_counts)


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
        error=CALCULATION_ERROR if case.status is SchemaChangeImpactStatus.FAILED else None,
    )

    out_of_date = impact.is_out_of_date(schema_hash=case.schema_hash, branched_from=case.branched_from)

    assert out_of_date is case.expected


@dataclass(frozen=True)
class BeforeMergeOutOfDateCase:
    name: str
    expected: bool | None
    status: SchemaChangeImpactStatus = SchemaChangeImpactStatus.DONE
    schema_hash: str = SCHEMA_HASH
    default_branch_schema_hash: str = DEFAULT_SCHEMA_HASH
    branched_from: str = BRANCHED_FROM
    staged_schema_change_id: str | None = None
    recorded_staged_id: str | None = None
    branch_version: int | None = 1
    default_branch_version: int | None = 3


BEFORE_MERGE_OUT_OF_DATE_CASES = [
    BeforeMergeOutOfDateCase(name="all_match", expected=False),
    BeforeMergeOutOfDateCase(name="branch_schema", schema_hash=OTHER_SCHEMA_HASH, expected=True),
    BeforeMergeOutOfDateCase(name="default_schema", default_branch_schema_hash=OTHER_SCHEMA_HASH, expected=True),
    BeforeMergeOutOfDateCase(name="rebase", branched_from=CALCULATED_BRANCHED_FROM, expected=True),
    BeforeMergeOutOfDateCase(name="staging", staged_schema_change_id="new-change", expected=True),
    BeforeMergeOutOfDateCase(name="discard", recorded_staged_id="discarded", expected=True),
    BeforeMergeOutOfDateCase(name="branch_version", branch_version=3, expected=True),
    BeforeMergeOutOfDateCase(name="default_version", default_branch_version=5, expected=True),
    BeforeMergeOutOfDateCase(name="no_branch_version", branch_version=None, expected=True),
    BeforeMergeOutOfDateCase(name="running", status=SchemaChangeImpactStatus.RUNNING, expected=None),
    BeforeMergeOutOfDateCase(name="failed", status=SchemaChangeImpactStatus.FAILED, expected=None),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in BEFORE_MERGE_OUT_OF_DATE_CASES])
def test_before_merge_out_of_date(case: BeforeMergeOutOfDateCase) -> None:
    is_done = case.status is SchemaChangeImpactStatus.DONE
    impact = _build_impact(
        test_case=ImpactFieldsCase(
            name=case.name,
            impact_type=SchemaChangeImpactType.BEFORE_MERGE,
            status=case.status,
            branched_from=BRANCHED_FROM if is_done else None,
            schema_hash=SCHEMA_HASH if is_done else None,
            default_branch_schema_hash=DEFAULT_SCHEMA_HASH if is_done else None,
            error=CALCULATION_ERROR if case.status is SchemaChangeImpactStatus.FAILED else None,
        )
    )

    if is_done:
        impact = replace(
            impact, branch_version=1, default_branch_version=3, staged_schema_change_id=case.recorded_staged_id
        )
    out_of_date = impact.before_merge_inputs_changed(
        schema_hash=case.schema_hash,
        default_branch_schema_hash=case.default_branch_schema_hash,
        branched_from=case.branched_from,
        staged_schema_change_id=case.staged_schema_change_id,
        branch_version=case.branch_version,
        default_branch_version=case.default_branch_version,
    )

    assert out_of_date is case.expected


PROFILE_KIND_COUNTS = (MigrationKindCount(kind="ProfileDcimDevice", node_count=3, deleted_count=0),)
NOT_PLANNED_MIGRATION_STATUSES = [
    status for status in SchemaChangeMigrationStatus if status is not SchemaChangeMigrationStatus.PLANNED
]


def _build_migration(
    status: SchemaChangeMigrationStatus,
    kind_counts: tuple[MigrationKindCount, ...],
    kind_counts_unknown_reason: SchemaChangeMigrationCountUnknownReason | None,
) -> SchemaChangeMigration:
    return SchemaChangeMigration(
        uuid="2c4e6a8b-4444-4c1d-9e2f-3a5b7c9d1e0f",
        position=0,
        migration_name="attribute.unique.update",
        path_type=SchemaPathType.ATTRIBUTE,
        schema_kind="DcimDevice",
        field_name="serial",
        property_name="unique",
        status=status,
        created_at="2026-12-07T10:00:00.000000Z",
        updated_at="2026-12-07T10:00:00.000000Z",
        kind_counts=kind_counts,
        kind_counts_unknown_reason=kind_counts_unknown_reason,
    )


@dataclass(frozen=True)
class MigrationCountFieldsCase:
    name: str
    status: SchemaChangeMigrationStatus
    kind_counts: tuple[MigrationKindCount, ...]
    kind_counts_unknown_reason: SchemaChangeMigrationCountUnknownReason | None


POSSIBLE_MIGRATION_COUNT_FIELDS_CASES: list[MigrationCountFieldsCase] = [
    MigrationCountFieldsCase(
        name="planned_and_counted",
        status=SchemaChangeMigrationStatus.PLANNED,
        kind_counts=PROFILE_KIND_COUNTS,
        kind_counts_unknown_reason=None,
    ),
    MigrationCountFieldsCase(
        name="planned_and_counted_with_no_node_to_change",
        status=SchemaChangeMigrationStatus.PLANNED,
        kind_counts=(),
        kind_counts_unknown_reason=None,
    ),
    MigrationCountFieldsCase(
        name="planned_and_not_counted_with_its_reason",
        status=SchemaChangeMigrationStatus.PLANNED,
        kind_counts=(),
        kind_counts_unknown_reason=SchemaChangeMigrationCountUnknownReason.KIND_REMOVED,
    ),
    *[
        MigrationCountFieldsCase(
            name=f"{status.value}_with_no_count_and_no_reason",
            status=status,
            kind_counts=(),
            kind_counts_unknown_reason=None,
        )
        for status in NOT_PLANNED_MIGRATION_STATUSES
    ],
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in POSSIBLE_MIGRATION_COUNT_FIELDS_CASES])
def test_migration_record_with_the_count_fields_of_its_status_is_built(test_case: MigrationCountFieldsCase) -> None:
    record = _build_migration(
        status=test_case.status,
        kind_counts=test_case.kind_counts,
        kind_counts_unknown_reason=test_case.kind_counts_unknown_reason,
    )

    assert (record.status, record.kind_counts, record.kind_counts_unknown_reason) == (
        test_case.status,
        test_case.kind_counts,
        test_case.kind_counts_unknown_reason,
    )


@dataclass(frozen=True)
class ImpossibleMigrationCountFieldsCase:
    name: str
    status: SchemaChangeMigrationStatus
    kind_counts: tuple[MigrationKindCount, ...]
    kind_counts_unknown_reason: SchemaChangeMigrationCountUnknownReason | None
    message: str


IMPOSSIBLE_MIGRATION_COUNT_FIELDS_CASES: list[ImpossibleMigrationCountFieldsCase] = [
    ImpossibleMigrationCountFieldsCase(
        name="planned_with_counts_and_a_reason",
        status=SchemaChangeMigrationStatus.PLANNED,
        kind_counts=PROFILE_KIND_COUNTS,
        kind_counts_unknown_reason=SchemaChangeMigrationCountUnknownReason.KIND_REMOVED,
        message="A SchemaChangeMigration holds both counts by kind and a reason why it was not counted",
    ),
    *[
        ImpossibleMigrationCountFieldsCase(
            name=f"{status.value}_with_a_reason",
            status=status,
            kind_counts=(),
            kind_counts_unknown_reason=SchemaChangeMigrationCountUnknownReason.KIND_REMOVED,
            message=(
                f"A SchemaChangeMigration with the status '{status.value}' holds a reason why it was not counted; "
                "only a planned migration holds one"
            ),
        )
        for status in NOT_PLANNED_MIGRATION_STATUSES
    ],
    *[
        ImpossibleMigrationCountFieldsCase(
            name=f"{status.value}_with_counts",
            status=status,
            kind_counts=PROFILE_KIND_COUNTS,
            kind_counts_unknown_reason=None,
            message=(
                f"A SchemaChangeMigration with the status '{status.value}' holds counts by kind; only a planned "
                "migration holds them"
            ),
        )
        for status in NOT_PLANNED_MIGRATION_STATUSES
    ],
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in IMPOSSIBLE_MIGRATION_COUNT_FIELDS_CASES])
def test_migration_record_with_count_fields_that_its_status_does_not_hold_is_refused(
    test_case: ImpossibleMigrationCountFieldsCase,
) -> None:
    with pytest.raises(ValueError, match=f"^{test_case.message}$"):
        _build_migration(
            status=test_case.status,
            kind_counts=test_case.kind_counts,
            kind_counts_unknown_reason=test_case.kind_counts_unknown_reason,
        )
