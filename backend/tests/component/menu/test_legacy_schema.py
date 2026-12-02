from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core import registry
from infrahub.core.node import Node
from infrahub.core.protocols import CoreMenuItem
from infrahub.core.schema import SchemaRoot, core_models, internal_schema
from infrahub.core.schema.definitions.deprecated import deprecated_models
from infrahub.menu.models import MenuItemDefinition, MenuItemDict

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase


async def test_menu_item_from_node_without_collapsed_attribute_reads_false(
    db: InfrahubDatabase, default_branch: Branch
) -> None:
    schema_branch = registry.schema.register_schema(schema=SchemaRoot(**internal_schema), branch=default_branch.name)
    schema_branch.load_schema(schema=SchemaRoot(**core_models))
    schema_branch.load_schema(schema=SchemaRoot(**deprecated_models))
    schema_branch.process()
    for kind in ("CoreMenu", "CoreMenuItem"):
        menu_schema = schema_branch.get(name=kind, duplicate=True)
        menu_schema.attributes = [attr for attr in menu_schema.attributes if attr.name != "collapsed"]
        schema_branch.set(name=kind, schema=menu_schema)

    node = await Node.init(db=db, schema=CoreMenuItem, branch=default_branch)
    await node.new(db=db, namespace="Custom", name="LegacyItem", label="Legacy")

    assert "collapsed" not in node.get_schema().attribute_names
    assert MenuItemDict.from_node(obj=node).collapsed is False
    assert (await MenuItemDefinition.from_node(node=node)).collapsed is False
