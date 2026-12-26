"""The memory of the queries that close the global edges no branch reads does not grow with the fields times the branches.

Neo4j counts the memory of every key for each distinct row of a `Distinct` and each group of an aggregation, and holds
every group until the last row.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core import registry
from infrahub.core.migrations.query.attribute_remove import AttributeRemoveQuery
from infrahub.core.query.node_agnostic_retirement import RetireNodeAgnosticFieldsQuery
from infrahub.core.timestamp import Timestamp
from tests.helpers.query_plan import explain_plan_operators, operators_comparing
from tests.helpers.schema.agnostic_retirement import AGNOSTIC_RETIREMENT_SCHEMA, WIDGET_KIND

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.query import Query
    from infrahub.database import InfrahubDatabase


@dataclass(frozen=True)
class RetentionQueryCase:
    name: str
    query_class: type[Query]
    arguments: dict[str, Any] = field(default_factory=dict)


CASES = [
    RetentionQueryCase(
        name="remove-an-attribute",
        query_class=AttributeRemoveQuery,
        arguments={"attribute_name": "serial", "node_kinds": [WIDGET_KIND]},
    ),
    RetentionQueryCase(
        name="merge-the-deletion-of-objects",
        query_class=RetireNodeAgnosticFieldsQuery,
        arguments={"node_uuids": ["object-id"]},
    ),
]


class TestAgnosticRetentionQueryPlans:
    @pytest.fixture(scope="class")
    def widget_schema(self, default_branch_scope_class: Branch) -> None:
        registry.schema.register_schema(schema=AGNOSTIC_RETIREMENT_SCHEMA, branch=default_branch_scope_class.name)

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in CASES])
    async def test_no_row_is_compared_on_the_list_of_branches(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, widget_schema: None, case: RetentionQueryCase
    ) -> None:
        query = await case.query_class.init(
            db=db, branch=default_branch_scope_class, at=Timestamp(), user_id="account-id", **case.arguments
        )

        operators = await explain_plan_operators(db=db, query=query)

        assert any("AS branch_windows" in operator for operator in operators)
        assert operators_comparing(operators=operators, variable="branch_windows") == []

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in CASES])
    async def test_the_branches_are_counted_for_one_field_at_a_time(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, widget_schema: None, case: RetentionQueryCase
    ) -> None:
        query = await case.query_class.init(
            db=db, branch=default_branch_scope_class, at=Timestamp(), user_id="account-id", **case.arguments
        )

        operators = await explain_plan_operators(db=db, query=query)

        counts_per_branch = [operator for operator in operators if operator.endswith("AS live_peer_count")]
        assert len(counts_per_branch) == 1
        assert operators_comparing(operators=counts_per_branch, variable="field") == []
