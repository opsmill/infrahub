from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core import registry
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.protocols import CoreMenuItem
from infrahub.core.schema import SchemaRoot, core_models, internal_schema
from infrahub.core.schema.definitions.deprecated import deprecated_models
from infrahub.menu.models import MenuItemDefinition, MenuItemDict

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase


async def _legacy_menu_item(db: InfrahubDatabase, branch: Branch) -> CoreMenuItem:
    schema_branch = registry.schema.register_schema(schema=SchemaRoot(**internal_schema), branch=branch.name)
    schema_branch.load_schema(schema=SchemaRoot(**core_models))
    schema_branch.load_schema(schema=SchemaRoot(**deprecated_models))
    schema_branch.process()
    for kind in ("CoreMenu", "CoreMenuItem"):
        menu_schema = schema_branch.get(name=kind, duplicate=True)
        menu_schema.attributes = [attr for attr in menu_schema.attributes if attr.name != "collapsed"]
        schema_branch.set(name=kind, schema=menu_schema)
    await registry.schema.load_schema_to_db(schema=schema_branch, branch=branch, db=db)

    menu_item_schema = (await registry.schema.load_schema_from_db(db=db, branch=branch)).get_node(name="CoreMenuItem")
    assert "collapsed" not in menu_item_schema.attribute_names
    menu_item = await Node.init(db=db, schema=menu_item_schema, branch=branch)
    await menu_item.new(db=db, namespace="Custom", name="LegacyItem", label="Legacy")
    await menu_item.save(db=db)
    return await NodeManager.get_one(db=db, kind=CoreMenuItem, id=menu_item.id, branch=branch, raise_on_error=True)


async def test_menu_item_dict_from_node_without_collapsed_attribute(
    db: InfrahubDatabase, default_branch: Branch
) -> None:
    node = await _legacy_menu_item(db=db, branch=default_branch)

    assert MenuItemDict.from_node(obj=node).collapsed is False


async def test_menu_item_definition_from_node_without_collapsed_attribute(
    db: InfrahubDatabase, default_branch: Branch
) -> None:
    node = await _legacy_menu_item(db=db, branch=default_branch)

    assert (await MenuItemDefinition.from_node(node=node)).collapsed is False
