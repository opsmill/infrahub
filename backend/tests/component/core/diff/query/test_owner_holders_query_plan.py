"""The diff of the owner holders starts from the edges of the branch, through their `branch` index."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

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
BRANCH_SEEK = re.compile(r"RelationshipIndexSeek.*:(\w+)\(branch\)\]-.* WHERE branch = \$branch_name")


async def test_owner_holders_diff_seeks_the_branch_index_of_each_edge_type(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: None
) -> None:
    dataset = await load_owner_dataset(db=db, default_branch=default_branch)
    template = await site_template(db=db, default_branch=default_branch, dataset=dataset)
    for index in range(MAIN_SITE_COUNT):
        await site_from(db=db, branch=default_branch, template=template, name=f"site-{index}")
    # Statistics sampled before the branch exists see a single `branch` value, as on a database not resampled since.
    await refresh_planner_statistics(db=db)
    from_time = Timestamp()
    branch = await create_branch(db=db, branch_name="owner-plan")
    await site_from(db=db, branch=branch, template=template, name="site-on-branch")
    query = DiffOwnerHoldersQuery(branch=branch, from_time=from_time, to_time=Timestamp())

    plan_operators = await explain_plan_operators(db=db, query=query)

    assert [
        operator
        for operator in plan_operators
        if any(scan in operator.partition(": ")[0] for scan in WHOLE_INDEX_SCANS)
    ] == []
    assert {match.group(1) for operator in plan_operators if (match := BRANCH_SEEK.search(operator))} == {
        "HAS_OWNER",
        "HAS_SOURCE",
        "HAS_OWNER_SOURCE",
    }
