"""The owner diff and the owner merge start from the edges of the branch, through their `branch` index."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

import pytest

from infrahub.core.diff.query.bulk_merge import BulkMergeOwnershipEdgesQuery
from infrahub.core.diff.query.ownership import DiffOwnerHoldersQuery
from infrahub.core.initialization import create_branch
from infrahub.core.timestamp import Timestamp
from tests.helpers.ownership import load_owner_dataset, site_from, site_template
from tests.helpers.planner_statistics import refresh_planner_statistics
from tests.helpers.query_plan import explain_plan_operators

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase

# With this many sites on main, the planner scans the whole `branch` index when the hint lets it choose.
MAIN_SITE_COUNT = 300
WHOLE_INDEX_SCANS = ("AllNodesScan", "AllRelationshipsScan", "RelationshipTypeScan", "RelationshipIndexScan")


def _branch_seeks(plan_operators: list[str], branch_param: str) -> set[str]:
    seek = re.compile(rf"RelationshipIndexSeek.*:(\w+)\(branch\)\]-.* WHERE branch = \${branch_param}")
    return {match.group(1) for operator in plan_operators if (match := seek.search(operator))}


def _whole_index_scans(plan_operators: list[str]) -> list[str]:
    return [
        operator
        for operator in plan_operators
        if any(scan in operator.partition(": ")[0] for scan in WHOLE_INDEX_SCANS)
    ]


@pytest.mark.neo4j
class TestOwnerQueryPlans:
    @pytest.fixture(scope="class")
    async def owner_branch(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, register_core_models_schema_scope_class: None
    ) -> tuple[Branch, Timestamp]:
        dataset = await load_owner_dataset(db=db, default_branch=default_branch_scope_class)
        template = await site_template(db=db, default_branch=default_branch_scope_class, dataset=dataset)
        for index in range(MAIN_SITE_COUNT):
            await site_from(db=db, branch=default_branch_scope_class, template=template, name=f"site-{index}")
        # Statistics sampled before the branch exists see a single `branch` value, as on a database not resampled since.
        await refresh_planner_statistics(db=db)
        from_time = Timestamp()
        branch = await create_branch(db=db, branch_name="owner-plan")
        await site_from(db=db, branch=branch, template=template, name="site-on-branch")
        return branch, from_time

    async def test_owner_holders_diff_seeks_the_branch_index_of_each_edge_type(
        self, db: InfrahubDatabase, owner_branch: tuple[Branch, Timestamp]
    ) -> None:
        branch, from_time = owner_branch
        query = DiffOwnerHoldersQuery(
            branch=branch, from_time=from_time, to_time=Timestamp(), id_function_name=db.get_id_function_name()
        )

        plan_operators = await explain_plan_operators(db=db, query=query)

        assert _whole_index_scans(plan_operators) == []
        assert _branch_seeks(plan_operators, "branch_name") == {"HAS_OWNER", "HAS_SOURCE", "HAS_OWNER_SOURCE"}

    async def test_owner_edges_merge_seeks_the_branch_index_of_each_edge_type(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, owner_branch: tuple[Branch, Timestamp]
    ) -> None:
        branch, _ = owner_branch
        query = BulkMergeOwnershipEdgesQuery(
            branch=branch,
            at=Timestamp(),
            target_branch=default_branch_scope_class,
            excluded_node_uuids=[],
            excluded_owner_holders=[],
        )

        plan_operators = await explain_plan_operators(db=db, query=query)

        assert _whole_index_scans(plan_operators) == []
        assert _branch_seeks(plan_operators, "source_branch") == {
            "HAS_OWNER",
            "HAS_SOURCE",
            "HAS_OWNER_SOURCE",
            "HAS_LINEAGE_SET",
            "HAS_TARGET_LINEAGE_SET",
        }
