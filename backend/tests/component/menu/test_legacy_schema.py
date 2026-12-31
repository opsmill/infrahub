from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core import registry
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.protocols import CoreMenuItem
from infrahub.core.schema import SchemaRoot, core_models, internal_schema
from infrahub.core.schema.definitions.deprecated import deprecated_models
from infrahub.menu.models import MenuItemDefinition, MenuItemDict
from infrahub.menu.repository import MenuRepository

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase


def _register_schema_without_collapsed(branch: Branch) -> None:
    schema_branch = registry.schema.register_schema(schema=SchemaRoot(**internal_schema), branch=branch.name)
    schema_branch.load_schema(schema=SchemaRoot(**core_models))
    schema_branch.load_schema(schema=SchemaRoot(**deprecated_models))
    schema_branch.process()
    for kind in ("CoreMenu", "CoreMenuItem"):
        menu_schema = schema_branch.get(name=kind, duplicate=True)
        menu_schema.attributes = [attr for attr in menu_schema.attributes if attr.name != "collapsed"]
        schema_branch.set(name=kind, schema=menu_schema)


async def test_menu_item_from_node_without_collapsed_attribute_reads_false(
    db: InfrahubDatabase, default_branch: Branch
) -> None:
    _register_schema_without_collapsed(branch=default_branch)

    node = await Node.init(db=db, schema=CoreMenuItem, branch=default_branch)
    await node.new(db=db, namespace="Custom", name="LegacyItem", label="Legacy")

    assert "collapsed" not in node.get_schema().attribute_names
    assert MenuItemDict.from_node(obj=node).collapsed is False
    assert (await MenuItemDefinition.from_node(node=node)).collapsed is False


async def test_update_menu_item_without_collapsed_attribute_skips_collapsed(
    db: InfrahubDatabase, default_branch: Branch
) -> None:
    _register_schema_without_collapsed(branch=default_branch)

    node = await Node.init(db=db, schema=CoreMenuItem, branch=default_branch)
    await node.new(db=db, namespace="Custom", name="LegacyItem", label="Legacy")
    await node.save(db=db)

    existing_item = MenuItemDict.from_node(obj=node)
    new_item = existing_item.model_copy(update={"label": "Renamed", "collapsed": True})

    await MenuRepository(db=db).update_menu_item(
        node=node, existing_menu_item=existing_item, new_menu_item=new_item, parent=None
    )

    stored = await NodeManager.get_one(db=db, id=node.id, kind=CoreMenuItem, branch=default_branch, raise_on_error=True)
    assert stored.label.value == "Renamed"
