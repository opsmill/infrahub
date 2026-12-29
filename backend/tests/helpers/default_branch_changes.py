"""A branch that changed and created nodes, and a default branch that then changed the schema of these nodes."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.registry import registry
from infrahub.core.schema import SchemaRoot
from tests.helpers.schema_load import (
    kind_definition,
    load_schema_on_branch,
    renamed_attribute,
    schema_file,
    store_default_branch_schema,
)
from tests.helpers.stored_attributes import read_stored_attribute_values
from tests.node_creation import create_and_save

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase

CABLE_KIND = "TestingCable"
RACK_KIND = "TestingRack"
SENSOR_KIND = "TestingSensor"
SITE_KIND = "TestingSite"
GADGET_KIND = "TestingGadget"

NAME: dict[str, Any] = {"name": "name", "kind": "Text"}
NOTE: dict[str, Any] = {"name": "note", "kind": "Text", "optional": True}
COLOR: dict[str, Any] = {"name": "color", "kind": "Text", "optional": True}
SERIAL: dict[str, Any] = {"name": "serial", "kind": "Text", "optional": True, "branch": "agnostic"}
SIZE: dict[str, Any] = {"name": "size", "kind": "Number", "optional": True, "default_value": 3}
DOCUMENTATION = "documentation"
"""A property that every node kind has, and that the stored schema of the default branch does not have at first."""


@dataclass(frozen=True)
class NodesOfAChangedSchema:
    branch: Branch
    node_ids: dict[str, str]
    """The ID of the node of each kind, by the kind."""


@dataclass(frozen=True, kw_only=True)
class LaterAttributeCase:
    """The values that a node of the branch holds for one attribute after the schema changes of the default branch ran on it."""

    name: str
    kind: str
    attribute_name: str
    values: list[str]
    actual_behavior: str
    """What gives the node other values today."""


VALUES_MESSAGE = "the node holds one attribute with this name, and its value"

LATER_ATTRIBUTE_CASES = [
    LaterAttributeCase(
        name="attribute-added-after-the-removal-of-one-with-the-same-name",
        kind=CABLE_KIND,
        attribute_name="color",
        values=["new"],
        actual_behavior=(
            "the removal runs again on a node that the branch changed, and empties the attribute that the default branch "
            "added later with the same name"
        ),
    ),
    LaterAttributeCase(
        name="attribute-added-under-the-name-that-a-rename-freed",
        kind=RACK_KIND,
        attribute_name="color",
        values=["new"],
        actual_behavior=(
            "the rename runs again on a node that the branch changed, and takes the attribute that the default branch "
            "added later with the old name"
        ),
    ),
    LaterAttributeCase(
        name="renamed-attribute-whose-old-name-has-another-attribute",
        kind=RACK_KIND,
        attribute_name="paint",
        values=["old"],
        actual_behavior=(
            "the rename runs again on a node that the branch changed, and gives the new name also to the attribute that "
            "the default branch added later with the old name"
        ),
    ),
    LaterAttributeCase(
        name="renamed-branch-agnostic-attribute",
        kind=SENSOR_KIND,
        attribute_name="asset_tag",
        values=["S1"],
        actual_behavior=(
            "the rename runs again on a node that the branch changed, and adds a second attribute with the new name"
        ),
    ),
]


async def read_attribute_values(db: InfrahubDatabase, branch: Branch, node_id: str, attribute_name: str) -> list[Any]:
    """Return the value of each active attribute with this name that a node holds on a branch."""
    values = await read_stored_attribute_values(db=db, branch=branch, node_ids=[node_id])
    return values[node_id].get(attribute_name, [])


async def change_the_schema_of_the_nodes_of_a_branch(
    db: InfrahubDatabase, default_branch: Branch, branch_name: str
) -> NodesOfAChangedSchema:
    """Store the schema of the default branch, create a branch, then change the schema of its nodes on the default branch.

    - The cable: the default branch removes its `color`, adds another `color`, and sets it.
    - The rack: the default branch renames its `color` to `paint`, adds another `color`, and sets it.
    - The sensor: the default branch renames its branch-agnostic `serial` to `asset_tag`.
    - The kinds: the default branch adds a property to every node kind, as an update of the core schema does.
    - The site, of a branch-agnostic kind: the default branch adds `size`.

    The branch changes the `note` of the cable, the rack and the sensor and adds the kind of the gadgets before these schema
    changes, and creates the site after them.
    """
    schema = registry.schema.get_schema_branch(name=default_branch.name)
    node_kind = schema.get_node(name="SchemaNode")
    documentation = node_kind.get_attribute(name=DOCUMENTATION)
    node_kind.attributes = [attribute for attribute in node_kind.attributes if attribute.name != DOCUMENTATION]
    schema.set(name="SchemaNode", schema=node_kind)
    await store_default_branch_schema(db=db, default_branch=default_branch)

    async def load(*kinds: dict[str, Any]) -> None:
        await load_schema_on_branch(db=db, branch=default_branch, schema=SchemaRoot(**schema_file(*kinds)))

    await load(
        kind_definition("Cable", attributes=[NAME, NOTE, COLOR]),
        kind_definition("Rack", attributes=[NAME, NOTE, COLOR]),
        kind_definition("Sensor", attributes=[NAME, NOTE, SERIAL]),
        kind_definition("Site", attributes=[NAME], branch="agnostic"),
    )
    cable = await create_and_save(db=db, branch=default_branch, schema=CABLE_KIND, name="cable", color="old")
    rack = await create_and_save(db=db, branch=default_branch, schema=RACK_KIND, name="rack", color="old")
    sensor = await create_and_save(db=db, branch=default_branch, schema=SENSOR_KIND, name="sensor", serial="S1")

    branch = await create_branch(db=db, branch_name=branch_name)
    for node_id in (cable.id, rack.id, sensor.id):
        await _set_attribute(db=db, branch=branch, node_id=node_id, name="note", value="changed on the branch")
    await load_schema_on_branch(
        db=db, branch=branch, schema=SchemaRoot(**schema_file(kind_definition("Gadget", attributes=[NAME])))
    )

    await load(
        {
            "name": "Node",
            "namespace": "Schema",
            "attributes": [{"name": DOCUMENTATION, "kind": documentation.kind, "optional": True}],
        },
        kind_definition("Cable", attributes=[{**COLOR, "state": "absent"}]),
        kind_definition("Rack", attributes=[renamed_attribute(default_branch, RACK_KIND, COLOR, "paint")]),
        kind_definition("Sensor", attributes=[renamed_attribute(default_branch, SENSOR_KIND, SERIAL, "asset_tag")]),
        kind_definition("Site", attributes=[SIZE], branch="agnostic"),
    )
    await load(kind_definition("Cable", attributes=[COLOR]), kind_definition("Rack", attributes=[COLOR]))
    for node_id in (cable.id, rack.id):
        await _set_attribute(db=db, branch=default_branch, node_id=node_id, name="color", value="new")

    site = await create_and_save(db=db, branch=branch, schema=SITE_KIND, name="site")
    return NodesOfAChangedSchema(
        branch=branch,
        node_ids={CABLE_KIND: cable.id, RACK_KIND: rack.id, SENSOR_KIND: sensor.id, SITE_KIND: site.id},
    )


async def _set_attribute(db: InfrahubDatabase, branch: Branch, node_id: str, name: str, value: str) -> None:
    node = await NodeManager.get_one(db=db, branch=branch, id=node_id, raise_on_error=True)
    node.get_attribute(name=name).value = value
    await node.save(db=db)
