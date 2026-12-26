"""The re-anchoring query keeps the list of branches out of the keys Neo4j compares rows on."""

from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.migrations.graph.m082_reanchor_number_pool_reservations.queries import ReanchorNumberPoolRecordsQuery
from infrahub.core.timestamp import Timestamp
from tests.helpers.query_plan import explain_plan_operators, operators_comparing

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase


async def test_no_record_is_compared_on_the_list_of_branches(db: InfrahubDatabase, default_branch: Branch) -> None:
    """Neo4j counts the memory of such a key for each distinct row, so it would grow with the records times the branches."""
    query = await ReanchorNumberPoolRecordsQuery.init(db=db, at=Timestamp(), batch_size=10)

    operators = await explain_plan_operators(db=db, query=query)

    assert any("AS branch_windows" in operator for operator in operators)
    assert operators_comparing(operators=operators, variable="branch_windows") == []
