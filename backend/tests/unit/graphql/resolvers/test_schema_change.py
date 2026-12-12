from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub.core.schema_change.enums import (
    SchemaChangeApplicationStatus,
    SchemaChangeApplicationType,
    SchemaChangeImpactStatus,
    SchemaChangeImpactType,
)
from infrahub.core.schema_change.failing_node_filter import FailingNodeScope
from infrahub.core.schema_change.models import SchemaChangeApplication, SchemaChangeImpact
from infrahub.core.schema_change.staging.data_change_counter import DataChangeCounts
from infrahub.graphql.loaders.schema_change import SchemaChangeLoaders
from infrahub.graphql.resolvers.schema_change import (
    SchemaChangeImpactNodeValue,
    build_schema_change_application_node,
    build_schema_change_impact_node,
    data_changes_to_graphql,
    is_impact_out_of_date,
)

if TYPE_CHECKING:
    from infrahub.database import InfrahubDatabase

DEFAULT_BRANCH = "trunk"
AT = "2026-12-07T10:00:00.000000Z"
IMPACT_BRANCH = "branch-1"
CALCULATED_SCHEMA_HASH = "8f2c1d4e6a7b9c0d1e2f3a4b5c6d7e8f"
OTHER_SCHEMA_HASH = "0f1e2d3c4b5a69788796a5b4c3d2e1f0"
CALCULATED_BRANCHED_FROM = "2026-12-01T08:00:00.000000Z"


def _open_no_session(read_only: bool = True) -> InfrahubDatabase:
    raise AssertionError(f"No session is opened to build the scope of failing nodes (read_only={read_only})")


@dataclass(frozen=True)
class ScopeCase:
    name: str
    application_type: SchemaChangeApplicationType
    branch: str
    source_branch: str | None
    expected: FailingNodeScope


SCOPE_CASES: list[ScopeCase] = [
    ScopeCase(
        name="merge",
        application_type=SchemaChangeApplicationType.MERGE,
        branch=DEFAULT_BRANCH,
        source_branch="branch-1",
        expected=FailingNodeScope(
            branch=DEFAULT_BRANCH, permission_branches=(DEFAULT_BRANCH,), fallback_branches=("branch-1",)
        ),
    ),
    ScopeCase(
        name="load_on_a_branch",
        application_type=SchemaChangeApplicationType.LOAD,
        branch="branch-1",
        source_branch=None,
        expected=FailingNodeScope(branch="branch-1", permission_branches=(DEFAULT_BRANCH, "branch-1")),
    ),
    ScopeCase(
        name="load_on_the_default_branch",
        application_type=SchemaChangeApplicationType.LOAD,
        branch=DEFAULT_BRANCH,
        source_branch=None,
        expected=FailingNodeScope(branch=DEFAULT_BRANCH, permission_branches=(DEFAULT_BRANCH,)),
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in SCOPE_CASES])
async def test_failing_nodes_of_an_application_are_checked_on_the_default_branch_and_its_branch_and_read_last_on_its_source_branch(
    case: ScopeCase,
) -> None:
    application = build_schema_change_application_node(
        application=SchemaChangeApplication(
            uuid="18a2cd60-1111-4a6b-9c3d-2e4f6a8b0c1d",
            branch=case.branch,
            application_type=case.application_type,
            status=SchemaChangeApplicationStatus.ROLLED_BACK,
            at=AT,
            created_at=AT,
            created_by="system",
            updated_at=AT,
            updated_by="system",
            source_branch=case.source_branch,
        ),
        loaders=SchemaChangeLoaders(open_session=_open_no_session),
        default_branch=DEFAULT_BRANCH,
    )

    assert application.failing_node_scope == case.expected


def _impact_node(status: SchemaChangeImpactStatus = SchemaChangeImpactStatus.DONE) -> SchemaChangeImpactNodeValue:
    is_done = status is SchemaChangeImpactStatus.DONE
    return build_schema_change_impact_node(
        impact=SchemaChangeImpact(
            uuid="18a2cd60-2222-4a6b-9c3d-2e4f6a8b0c1d",
            impact_type=SchemaChangeImpactType.STAGED,
            branch=IMPACT_BRANCH,
            status=status,
            calculated_at=AT,
            calculated_by="system",
            resolutions_hash="",
            refusals=(),
            branched_from=CALCULATED_BRANCHED_FROM if is_done else None,
            schema_hash=CALCULATED_SCHEMA_HASH if is_done else None,
        ),
        loaders=SchemaChangeLoaders(open_session=_open_no_session),
    )


def test_failing_nodes_of_a_staged_impact_are_read_and_checked_on_the_branch_of_the_impact_only() -> None:
    assert _impact_node().failing_node_scope == FailingNodeScope(
        branch=IMPACT_BRANCH, permission_branches=(IMPACT_BRANCH,)
    )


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
    out_of_date = is_impact_out_of_date(
        impact=_impact_node(status=case.status), schema_hash=case.schema_hash, branched_from=case.branched_from
    )

    assert out_of_date is case.expected


def test_data_changes_have_one_entry_for_each_kind_in_the_order_given_and_zero_for_a_kind_without_a_count() -> None:
    data_changes = data_changes_to_graphql(
        kinds=("DcimDevice", "DcimInterface", "LocationSite"),
        counts=DataChangeCounts(counts={"LocationSite": 2, "DcimDevice": 4}, limit_reached=False),
    )

    assert data_changes == [
        {"kind": "DcimDevice", "count": 4, "more": False},
        {"kind": "DcimInterface", "count": 0, "more": False},
        {"kind": "LocationSite", "count": 2, "more": False},
    ]


def test_every_data_change_has_more_set_when_the_count_stopped_at_its_limit() -> None:
    data_changes = data_changes_to_graphql(
        kinds=("DcimDevice", "LocationSite"),
        counts=DataChangeCounts(counts={"DcimDevice": 4, "LocationSite": 0}, limit_reached=True),
    )

    assert data_changes == [
        {"kind": "DcimDevice", "count": 4, "more": True},
        {"kind": "LocationSite", "count": 0, "more": True},
    ]
