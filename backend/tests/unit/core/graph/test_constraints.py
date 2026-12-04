from typing import Optional

import pytest
from pydantic import BaseModel, Field

from infrahub.core.graph.constraints import ConstraintManagerNeo4j, GraphPropertyType
from infrahub.database import InfrahubDatabase


class _ExampleNodeProperties(BaseModel):
    name: str
    pipe_optional: str | None = None
    typing_optional: Optional[int] = None  # noqa: UP045


class _ExampleNode(BaseModel):
    default_label: str = Field("ExampleNode")
    properties: _ExampleNodeProperties


class _ExampleRel(BaseModel):
    branch: str
    pipe_optional: str | None = None


@pytest.mark.parametrize(
    ("item_name", "item_property", "expected_type", "expected_mandatory"),
    [
        pytest.param("examplenode", "name", GraphPropertyType.STRING, True, id="node_required"),
        pytest.param("examplenode", "pipe_optional", GraphPropertyType.STRING, False, id="node_pipe_optional"),
        pytest.param("examplenode", "typing_optional", GraphPropertyType.INTEGER, False, id="node_typing_optional"),
        pytest.param("example_rel", "branch", GraphPropertyType.STRING, True, id="rel_required"),
        pytest.param("example_rel", "pipe_optional", GraphPropertyType.STRING, False, id="rel_pipe_optional"),
    ],
)
def test_constraint_manager_reads_required_and_optional_properties(
    unconnected_db: InfrahubDatabase,
    item_name: str,
    item_property: str,
    expected_type: GraphPropertyType,
    expected_mandatory: bool,
) -> None:
    manager = ConstraintManagerNeo4j.from_graph_schema(
        db=unconnected_db,
        schema={"nodes": {"ExampleNode": _ExampleNode}, "relationships": {"EXAMPLE_REL": _ExampleRel}},
    )

    matching = [
        (item.type, item.mandatory)
        for item in manager.items
        if item.item_name == item_name and item.property == item_property
    ]
    assert matching == [(expected_type, expected_mandatory)]
