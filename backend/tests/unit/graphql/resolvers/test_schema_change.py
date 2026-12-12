from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub.core.schema_change.enums import SchemaChangeApplicationStatus, SchemaChangeApplicationType
from infrahub.core.schema_change.failing_node_filter import FailingNodeScope
from infrahub.core.schema_change.models import SchemaChangeApplication
from infrahub.graphql.loaders.schema_change import SchemaChangeLoaders
from infrahub.graphql.resolvers.schema_change import build_schema_change_application_node

if TYPE_CHECKING:
    from infrahub.database import InfrahubDatabase

DEFAULT_BRANCH = "trunk"
AT = "2026-12-07T10:00:00.000000Z"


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
