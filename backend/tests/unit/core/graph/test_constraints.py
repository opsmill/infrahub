from typing import TYPE_CHECKING, cast

from pydantic import BaseModel

from infrahub.core.graph.constraints import (
    ConstraintManagerNeo4j,
    ConstraintNodeNeo4j,
    ConstraintRelNeo4j,
    GraphPropertyType,
)

if TYPE_CHECKING:
    from infrahub.database import InfrahubDatabase


class _ThingProperties(BaseModel):
    name: str
    description: str | None = None


class _ThingNode(BaseModel):
    default_label: str = "Thing"
    properties: _ThingProperties


class _LinkRelationship(BaseModel):
    name: str
    hierarchy: str | None = None


def test_an_optional_property_gets_a_constraint_that_is_not_mandatory() -> None:
    manager = ConstraintManagerNeo4j.from_graph_schema(
        db=cast("InfrahubDatabase", None),
        schema={"nodes": {"Thing": _ThingNode}, "relationships": {"LINK": _LinkRelationship}},
    )

    assert manager.nodes == [
        ConstraintNodeNeo4j(
            item_name="thing", item_label="Thing", property="name", type=GraphPropertyType.STRING, mandatory=True
        ),
        ConstraintNodeNeo4j(
            item_name="thing",
            item_label="Thing",
            property="description",
            type=GraphPropertyType.STRING,
            mandatory=False,
        ),
    ]
    assert manager.rels == [
        ConstraintRelNeo4j(
            item_name="link", item_label="LINK", property="name", type=GraphPropertyType.STRING, mandatory=True
        ),
        ConstraintRelNeo4j(
            item_name="link", item_label="LINK", property="hierarchy", type=GraphPropertyType.STRING, mandatory=False
        ),
    ]
