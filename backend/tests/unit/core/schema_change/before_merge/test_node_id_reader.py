from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub.core.migrations.schema.node_scope import BranchDiffNodesScope, CreatedNodesScope, MigrationScopeSelector
from infrahub.core.schema_change.before_merge.node_id_reader import BeforeMergeNodeIdReader
from infrahub.core.timestamp import Timestamp
from tests.constants import TestKind
from tests.unit.core.merge.helpers import BRANCHED_FROM, build_merge_plan
from tests.unit.core.schema_change.helpers import DEVICE_SPARE_SFPS_RELATIONSHIP
from tests.unit.core.schema_change.replay.helpers import ATTRIBUTES, RELATIONSHIPS, remove_element

from .helpers import RecordingMergeScopes, build_reading

if TYPE_CHECKING:
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.operations import SchemaOperation


@dataclass(frozen=True)
class ScopeCase:
    name: str
    on_default: tuple[SchemaOperation, ...]
    on_branch: tuple[SchemaOperation, ...]
    expected: tuple[BranchDiffNodesScope | CreatedNodesScope, ...]


BRANCH_SCOPE = BranchDiffNodesScope(diff_branch="feature")
DEFAULT_SCOPE = CreatedNodesScope(
    branches=["main"], created_from=Timestamp(BRANCHED_FROM), created_to=Timestamp("2026-12-07T10:00:00Z")
)
REMOVE_WEIGHT = remove_element(kind=TestKind.DEVICE, section=ATTRIBUTES, name="weight")
REMOVE_HEIGHT = remove_element(kind=TestKind.DEVICE, section=ATTRIBUTES, name="height")
REMOVE_SPARES = remove_element(kind=TestKind.DEVICE, section=RELATIONSHIPS, name=DEVICE_SPARE_SFPS_RELATIONSHIP)
SCOPE_CASES: tuple[ScopeCase, ...] = (
    ScopeCase(name="empty", on_default=(), on_branch=(), expected=()),
    ScopeCase(name="default_on_branch", on_default=(REMOVE_WEIGHT,), on_branch=(), expected=(BRANCH_SCOPE,)),
    ScopeCase(name="branch_on_default", on_default=(), on_branch=(REMOVE_WEIGHT,), expected=(DEFAULT_SCOPE,)),
    ScopeCase(
        name="both_directions",
        on_default=(REMOVE_WEIGHT,),
        on_branch=(REMOVE_HEIGHT,),
        expected=(BRANCH_SCOPE, DEFAULT_SCOPE),
    ),
    ScopeCase(
        name="two_migrations", on_default=(), on_branch=(REMOVE_WEIGHT, REMOVE_HEIGHT), expected=(DEFAULT_SCOPE,)
    ),
    ScopeCase(name="relationship_removal_runs_on_all_nodes", on_default=(), on_branch=(REMOVE_SPARES,), expected=()),
)


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in SCOPE_CASES])
async def test_resolves_only_the_scopes_needed_by_planned_migrations(
    equivalence_base_schema: SchemaBranch, case: ScopeCase
) -> None:
    plan = build_merge_plan(
        base_schema=equivalence_base_schema,
        default_branch_changes=[case.on_default] if case.on_default else [],
        branch_changes=[case.on_branch] if case.on_branch else [],
    )
    scopes = RecordingMergeScopes(branch_scope=BRANCH_SCOPE, default_scope=DEFAULT_SCOPE)
    reader = BeforeMergeNodeIdReader(scope_resolver=scopes, scope_selector=MigrationScopeSelector())

    node_ids = await reader.read(reading=build_reading(plan=plan))

    assert tuple(scopes.resolved) == case.expected
    assert node_ids.default_on_branch == (("branch-node",) if BRANCH_SCOPE in case.expected else ())
    assert node_ids.branch_on_default == (("default-node",) if DEFAULT_SCOPE in case.expected else ())
