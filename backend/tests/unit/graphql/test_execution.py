import gc
import weakref
from dataclasses import dataclass
from typing import Any

import pytest
from graphql import ExecutionContext, GraphQLError, GraphQLResolveInfo, build_schema

from infrahub.graphql.execution import QueryIdentity, execute_graphql_query
from tests.helpers.trace import recorded_spans

SCHEMA = build_schema(
    """
    type Query { greeting(name: String): String }
    type Mutation { rename(value: Int!): String }
    """
)
RECURSIVE_SCHEMA = build_schema("type Query { node: Node }  type Node { id: ID name: String child: Node }")


def reject_mutations(next: Any, root: Any, info: GraphQLResolveInfo, **kwargs: Any) -> Any:  # noqa: A002
    if info.operation.operation.value == "mutation":
        raise GraphQLError("mutations are rejected")
    return next(root, info, **kwargs)


async def test_middleware_runs_for_mutation() -> None:
    resolved: list[int] = []

    def rename(value: int, info: GraphQLResolveInfo) -> str:
        resolved.append(value)
        return "renamed"

    result = await execute_graphql_query(
        schema=SCHEMA,
        source="mutation { rename(value: 1) }",
        root_value={"rename": rename},
        middleware=[reject_mutations],
    )

    assert result.data == {"rename": None}
    assert [error.message for error in result.errors or []] == ["mutations are rejected"]
    assert resolved == []


async def test_invalid_variable_returns_graphql_error() -> None:
    result = await execute_graphql_query(
        schema=SCHEMA,
        source="mutation Rename($value: Int!) { rename(value: $value) }",
        variable_values={"value": "not-a-number"},
        middleware=[reject_mutations],
    )

    assert result.data is None
    assert [error.message for error in result.errors or []] == [
        "Variable '$value' got invalid value 'not-a-number'; Int cannot represent non-integer value: 'not-a-number'"
    ]


async def test_execution_context_class_is_used() -> None:
    created: list[ExecutionContext] = []

    class RecordingExecutionContext(ExecutionContext):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            created.append(self)

    result = await execute_graphql_query(
        schema=SCHEMA,
        source='{ greeting(name: "world") }',
        root_value={"greeting": "hello"},
        execution_context_class=RecordingExecutionContext,
    )

    assert result.errors is None
    assert result.data == {"greeting": "hello"}
    assert len(created) == 1


async def test_overlapping_fields_budget_rejects_repeated_inline_fragments() -> None:
    result = await execute_graphql_query(
        schema=RECURSIVE_SCHEMA,
        source="{ node { " + " ".join(["... on Node { id name child { id } }"] * 1000) + " } }",
    )

    assert result.data is None
    assert [error.message for error in result.errors or []] == [
        "Query is too complex to validate for overlapping fields: exceeded 250000 field comparisons."
        " Validation was aborted."
    ]


async def test_schema_is_released_after_executing_queries() -> None:
    schema = build_schema("type Query { greeting(name: String): String  count(n: Int): Int }")
    messages: list[list[str]] = []
    for source in ('{ greeting(name: "world") }', "{ farewell }", "{ greeting(name: 123) }", '{ count(n: "abc") }'):
        result = await execute_graphql_query(schema=schema, source=source, root_value={"greeting": "hello"})
        messages.append([error.message for error in result.errors or []])
    assert messages == [
        [],
        ["Cannot query field 'farewell' on type 'Query'."],
        ["String cannot represent a non string value: 123"],
        ['Int cannot represent non-integer value: "abc"'],
    ]

    released = weakref.ref(schema)
    del schema, result
    gc.collect()

    assert released() is None


async def test_repeated_queries_keep_their_validation_result() -> None:
    for _ in range(2):
        valid = await execute_graphql_query(
            schema=SCHEMA, source='{ greeting(name: "world") }', root_value={"greeting": "hello"}
        )
        invalid = await execute_graphql_query(schema=SCHEMA, source="{ farewell }")

        assert valid.data == {"greeting": "hello"}
        assert [error.message for error in invalid.errors or []] == ["Cannot query field 'farewell' on type 'Query'."]


async def test_truncated_escape_sequence_returns_syntax_error() -> None:
    result = await execute_graphql_query(schema=SCHEMA, source='{ greeting(name: "abc\\')

    assert result.data is None
    assert [error.message for error in result.errors or []] == [
        "Syntax Error: Invalid character escape sequence: '\\'."
    ]


@dataclass
class ExecutionSpanTestCase:
    name: str
    source: str
    requested_operation: str | None
    expected_type: str
    expected_operation: str


EXECUTION_SPAN_TEST_CASES: list[ExecutionSpanTestCase] = [
    ExecutionSpanTestCase(
        name="only_operation_of_the_document",
        source="query Greet { greeting }",
        requested_operation=None,
        expected_type="query",
        expected_operation="Greet",
    ),
    ExecutionSpanTestCase(
        name="named_mutation",
        source="mutation Rename { rename(value: 1) }",
        requested_operation=None,
        expected_type="mutation",
        expected_operation="Rename",
    ),
    ExecutionSpanTestCase(
        name="requested_operation_of_several",
        source="query Greet { greeting } query GreetAgain { greeting }",
        requested_operation="GreetAgain",
        expected_type="query",
        expected_operation="GreetAgain",
    ),
    ExecutionSpanTestCase(
        name="several_operations_and_none_requested",
        source="query Greet { greeting } query GreetAgain { greeting }",
        requested_operation=None,
        expected_type="query",
        expected_operation="",
    ),
    ExecutionSpanTestCase(
        name="anonymous_operation",
        source="{ greeting }",
        requested_operation=None,
        expected_type="query",
        expected_operation="",
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in EXECUTION_SPAN_TEST_CASES])
async def test_execution_span_names_the_operation(test_case: ExecutionSpanTestCase) -> None:
    with recorded_spans() as exporter:
        await execute_graphql_query(
            schema=SCHEMA,
            source=test_case.source,
            operation_name=test_case.requested_operation,
            query_identity=QueryIdentity(name="stored-query", branch="main", query_id="stored-query-id"),
        )
        (span,) = exporter.get_finished_spans()

    assert span.name == "execute_graphql"
    assert dict(span.attributes or {}) == {
        "name": "stored-query",
        "branch": "main",
        "query_id": "stored-query-id",
        "type": test_case.expected_type,
        "operation": test_case.expected_operation,
    }
