from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from infrahub.core.query import Query
    from infrahub.database import InfrahubDatabase


async def explain_plan_operators(db: InfrahubDatabase, query: Query) -> list[str]:
    """Return each operator of the plan Neo4j chooses for the query, as `operatorType: details`.

    Neo4j plans the query again for each call, because a cached plan may describe the graph of an earlier test.
    """
    rendered = query.render()
    _, metadata = await db.execute_query_with_metadata(
        query="CYPHER replan=force EXPLAIN\n" + rendered.text, params=rendered.params, name=f"explain_{query.name}"
    )
    return _plan_operators(metadata["plan"])


def _plan_operators(plan: dict[str, Any]) -> list[str]:
    operator = f"{plan.get('operatorType', '')}: {plan.get('args', {}).get('Details', '')}"
    return [operator] + [
        child_operator for child in plan.get("children", []) for child_operator in _plan_operators(child)
    ]


async def profile_peak_memory(db: InfrahubDatabase, query: Query) -> int:
    """Run the query once and return the peak memory that Neo4j reports for it, in bytes.

    The memory of this Python process, and of the rows it reads, is not included.

    Raises:
        ValueError: When the query changed the database, because the profile leaves out the memory of the changes.

    """
    rendered = query.render()
    _, metadata = await db.execute_query_with_metadata(
        query="PROFILE\n" + rendered.text, params=rendered.params, name=f"profile_{query.name}"
    )
    if metadata.get("stats", {}).get("contains-updates"):
        raise ValueError(f"{query.name} changed the database, and the profile leaves out the memory of the changes")
    return metadata["profile"]["args"]["GlobalMemory"]


def operators_comparing(operators: list[str], variable: str) -> list[str]:
    """Return the `Distinct` operators and the aggregations that have `variable` as a key.

    Neo4j counts the memory of the value of `variable` for each distinct row or group of these operators.
    """
    comparison = re.compile(rf"\w*(?:Distinct|Aggregation)\S*: (?:.*, )?{re.escape(variable)}(?:,|$)", re.DOTALL)
    return [operator for operator in operators if comparison.match(operator)]
