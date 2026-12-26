from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from infrahub.core.query import Query
    from infrahub.database import InfrahubDatabase


async def explain_plan_operators(db: InfrahubDatabase, query: Query) -> list[str]:
    """Return each operator of the plan Neo4j chooses for the query, as `operatorType: details`."""
    rendered = query.render()
    _, metadata = await db.execute_query_with_metadata(
        query="EXPLAIN\n" + rendered.text, params=rendered.params, name=f"explain_{query.name}"
    )
    return _plan_operators(metadata["plan"])


def _plan_operators(plan: dict[str, Any]) -> list[str]:
    operator = f"{plan.get('operatorType', '')}: {plan.get('args', {}).get('Details', '')}"
    return [operator] + [
        child_operator for child in plan.get("children", []) for child_operator in _plan_operators(child)
    ]


def operators_comparing(operators: list[str], variable: str) -> list[str]:
    """Return the operators that compare rows on `variable`, for which Neo4j counts the memory of its value once per row.

    These are the `Distinct` operators and the aggregations that have `variable` as a key.
    """
    comparison = re.compile(rf"\w*(?:Distinct|Aggregation)\S*: (?:.*, )?{re.escape(variable)}(?:,|$)", re.DOTALL)
    return [operator for operator in operators if comparison.match(operator)]
