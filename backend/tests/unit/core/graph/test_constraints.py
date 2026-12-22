from dataclasses import dataclass
from typing import Optional

import pytest
from pydantic import BaseModel, Field

from infrahub.core.graph.constraints import ConstraintManagerNeo4j, GraphPropertyType
from infrahub.database import InfrahubDatabase


class _ExampleNodeProperties(BaseModel):
    name: str
    pipe_optional: str | None = None
    typing_optional: Optional[int] = None  # noqa: UP045
    reversed_optional: None | float = None  # noqa: RUF036
    mixed: str | int


class _ExampleNode(BaseModel):
    default_label: str = Field("ExampleNode")
    properties: _ExampleNodeProperties


class _ExampleRel(BaseModel):
    branch: str
    pipe_optional: str | None = None
    mixed: int | str | None = None


@dataclass(frozen=True)
class ConstraintCase:
    name: str
    item: str
    field: str
    expected: list[tuple[GraphPropertyType, bool]]


CONSTRAINT_CASES: list[ConstraintCase] = [
    ConstraintCase(name="node_required", item="examplenode", field="name", expected=[(GraphPropertyType.STRING, True)]),
    ConstraintCase(
        name="node_pipe_optional",
        item="examplenode",
        field="pipe_optional",
        expected=[(GraphPropertyType.STRING, False)],
    ),
    ConstraintCase(
        name="node_typing_optional",
        item="examplenode",
        field="typing_optional",
        expected=[(GraphPropertyType.INTEGER, False)],
    ),
    ConstraintCase(
        name="node_reversed_optional",
        item="examplenode",
        field="reversed_optional",
        expected=[(GraphPropertyType.FLOAT, False)],
    ),
    ConstraintCase(name="node_mixed", item="examplenode", field="mixed", expected=[]),
    ConstraintCase(
        name="rel_required", item="example_rel", field="branch", expected=[(GraphPropertyType.STRING, True)]
    ),
    ConstraintCase(
        name="rel_pipe_optional",
        item="example_rel",
        field="pipe_optional",
        expected=[(GraphPropertyType.STRING, False)],
    ),
    ConstraintCase(name="rel_mixed_nullable", item="example_rel", field="mixed", expected=[]),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in CONSTRAINT_CASES])
def test_constraint_manager_reads_required_and_optional_properties(
    unconnected_db: InfrahubDatabase, test_case: ConstraintCase
) -> None:
    manager = ConstraintManagerNeo4j.from_graph_schema(
        db=unconnected_db,
        schema={"nodes": {"ExampleNode": _ExampleNode}, "relationships": {"EXAMPLE_REL": _ExampleRel}},
    )

    matching = [
        (item.type, item.mandatory)
        for item in manager.items
        if item.item_name == test_case.item and item.property == test_case.field
    ]
    assert matching == test_case.expected
