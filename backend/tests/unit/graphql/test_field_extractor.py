from __future__ import annotations

from dataclasses import dataclass
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

from graphql import (
    ExecutionResult,
    FieldNode,
    FragmentDefinitionNode,
    GraphQLResolveInfo,
    OperationDefinitionNode,
    build_schema,
    execute,
    parse,
)

from infrahub.graphql.field_extractor import extract_graphql_fields, extract_graphql_fields_for_request

if TYPE_CHECKING:
    from collections.abc import Callable


@dataclass(frozen=True)
class _ResolveInfoStub:
    """The only two members the extractor reads from the resolve info of a root field."""

    field_nodes: list[FieldNode]
    """Every node the document selects under the response key being resolved."""

    fragments: dict[str, FragmentDefinitionNode]
    """The fragment definitions of the document, keyed by name."""


def _extract(query: str) -> dict[str, Any]:
    """Extract the selection of the document's first root field, as its resolver would see it."""
    document = parse(query)
    operation = next(node for node in document.definitions if isinstance(node, OperationDefinitionNode))
    fragments = {node.name.value: node for node in document.definitions if isinstance(node, FragmentDefinitionNode)}
    field_nodes = [selection for selection in operation.selection_set.selections if isinstance(selection, FieldNode)]

    info = _ResolveInfoStub(field_nodes=field_nodes, fragments=fragments)
    return extract_graphql_fields(info=info)


def test_a_fragment_spread_inside_an_inline_fragment_is_expanded() -> None:
    """A spread nested in an inline fragment contributes the fragment's fields."""
    fields = _extract("""
        query {
          InfrahubRepositoryCommits(repository_id: "x") {
            ... on RepositoryCommits {
              ...CommitState
            }
          }
        }

        fragment CommitState on RepositoryCommits {
          condition
        }
    """)

    assert fields == {"condition": None}


def test_an_inline_fragment_inside_an_inline_fragment_is_expanded() -> None:
    """A nested inline fragment contributes the fields it selects, under their own names."""
    fields = _extract("""
        query {
          InfrahubRepositoryCommits(repository_id: "x") {
            ... on RepositoryCommits {
              ... on RepositoryCommits {
                condition
              }
            }
          }
        }
    """)

    assert fields == {"condition": None}


def test_sibling_fragment_spreads_contribute_both_selections() -> None:
    """Two spreads selecting the same field keep the sub-selections of both."""
    fields = _extract("""
        query {
          BuiltinTag {
            ...TagName
            ...TagId
          }
        }

        fragment TagName on BuiltinTag {
          edges { node { name } }
        }

        fragment TagId on BuiltinTag {
          edges { node { id } }
        }
    """)

    assert fields == {"edges": {"node": {"name": None, "id": None}}}


def test_a_field_selected_twice_keeps_both_nested_selections() -> None:
    """A field repeated under one response key keeps the sub-selections of every occurrence."""
    fields = _extract("""
        query {
          BuiltinTag {
            edges { node { name } }
            edges { node { id } }
          }
        }
    """)

    assert fields == {"edges": {"node": {"name": None, "id": None}}}


def test_same_root_field_selected_twice_keeps_both_selections() -> None:
    """A root field repeated as siblings is resolved once with every node, so both selections merge."""
    fields = _extract("""
        query {
          BuiltinTag { count }
          BuiltinTag { edges { node { name { value } } } }
        }
    """)

    assert fields == {"count": None, "edges": {"node": {"name": {"value": None}}}}


def test_sibling_inline_fragments_keep_both_nested_selections() -> None:
    """Two inline fragments selecting the same field keep the sub-selections of both."""
    fields = _extract("""
        query {
          BuiltinTag {
            ... on BuiltinTag {
              edges { node { name } }
            }
            ... on BuiltinTag {
              edges { node { id } }
            }
          }
        }
    """)

    assert fields == {"edges": {"node": {"name": None, "id": None}}}


SCHEMA = build_schema(
    """
    type Query {
        items: [Item]
    }

    type Item {
        name: String
        child: Item
    }
    """
)

QUERY = "{ items { child { name child { name } } } }"


class Item:
    def __init__(self, name: str, extracted: list[dict[str, Any]]) -> None:
        self.name = name
        self._extracted = extracted

    def child(self, info: GraphQLResolveInfo) -> Item:
        list_index = info.path.prev
        if list_index is not None and list_index.prev is not None and list_index.prev.key == "items":
            # Only the outer `child` field, directly under an item of the list, records what it extracts.
            self._extracted.append(extract_graphql_fields_for_request(info))
        return Item(name=f"{self.name}/child", extracted=self._extracted)


def run(query: str, context: Any) -> tuple[ExecutionResult, list[dict[str, Any]]]:
    extracted: list[dict[str, Any]] = []
    root = {"items": [Item(name=name, extracted=extracted) for name in ("a", "b", "c")]}
    result = execute(SCHEMA, parse(query), root_value=root, context_value=context)
    assert isinstance(result, ExecutionResult)
    assert result.errors is None
    return result, extracted


def test_field_is_extracted_once_per_request() -> None:
    _, extracted = run(QUERY, context=SimpleNamespace(extracted_fields={}))

    assert extracted[0] == {"name": None, "child": {"name": None}}
    assert len(extracted) == 3
    assert all(fields is extracted[0] for fields in extracted)


def test_each_request_extracts_its_own_fields() -> None:
    _, first = run(QUERY, context=SimpleNamespace(extracted_fields={}))
    _, second = run(QUERY, context=SimpleNamespace(extracted_fields={}))

    assert first[0] == second[0]
    assert first[0] is not second[0]


def test_context_without_a_cache_extracts_on_each_call() -> None:
    _, extracted = run(QUERY, context=SimpleNamespace())

    assert all(fields == {"name": None, "child": {"name": None}} for fields in extracted)
    assert len({id(fields) for fields in extracted}) == 3


def test_fields_from_a_fragment_are_extracted() -> None:
    _, extracted = run(
        "fragment F on Item { name } { items { child { ...F } } }", context=SimpleNamespace(extracted_fields={})
    )

    assert extracted == [{"name": None}] * 3


INTERFACE_SCHEMA = build_schema(
    """
    type Query {
        items: [Named]
    }

    interface Named {
        child: Leaf
    }

    type Item implements Named {
        child: Leaf
    }

    type Other implements Named {
        child: Leaf
    }

    type Leaf {
        name: String
        id: String
    }
    """
)


def test_fields_selected_again_under_a_type_condition_are_extracted_for_that_type_only() -> None:
    """Under an interface, an inline fragment adds field nodes for its own type after the shared first node."""
    extracted: dict[str, dict[str, Any]] = {}

    def record_child(typename: str) -> Callable[[GraphQLResolveInfo], dict[str, str]]:
        def resolve(info: GraphQLResolveInfo) -> dict[str, str]:
            extracted[typename] = extract_graphql_fields_for_request(info)
            return {"name": "leaf", "id": "1"}

        return resolve

    root = {
        "items": [
            {"__typename": "Other", "child": record_child("Other")},
            {"__typename": "Item", "child": record_child("Item")},
        ]
    }
    result = execute(
        INTERFACE_SCHEMA,
        parse("{ items { child { name } ... on Item { child { id } } } }"),
        root_value=root,
        context_value=SimpleNamespace(extracted_fields={}),
    )

    assert isinstance(result, ExecutionResult)
    assert result.errors is None
    assert extracted == {"Other": {"name": None}, "Item": {"name": None, "id": None}}
