from __future__ import annotations

from typing import TYPE_CHECKING

from tests.helpers.trace import recorded_spans

if TYPE_CHECKING:
    from infrahub.database import InfrahubDatabase


async def test_query_span_carries_the_server_timings_of_neo4j(db: InfrahubDatabase) -> None:
    with recorded_spans() as exported:
        await db.execute_query_with_metadata(query="UNWIND range(1, 3) AS value RETURN value", name="three_values")
        spans = exported.get_finished_spans()

    (query_span,) = [span for span in spans if span.name == "execute_db_query_with_metadata"]
    attributes = dict(query_span.attributes or {})
    assert sorted(attributes) == [
        "neo4j.result_available_after_ms",
        "neo4j.result_consumed_after_ms",
        "query",
        "query_name",
        "rows",
    ]
    assert attributes["query_name"] == "three_values"
    assert attributes["rows"] == 3
    assert isinstance(attributes["neo4j.result_available_after_ms"], int)
    assert isinstance(attributes["neo4j.result_consumed_after_ms"], int)
