from __future__ import annotations

from infrahub.core.schema import AttributeSchema, NodeSchema, SchemaRoot
from infrahub.core.schema.manager import SchemaManager
from infrahub.core.schema.schema_branch import SchemaBranch

WIDGET_KIND = "TestingWidget"


def _load_widget(schema_branch: SchemaBranch, *attribute_names: str) -> None:
    attributes = [AttributeSchema(name=name, kind="Text") for name in attribute_names]
    widget = NodeSchema(name="Widget", namespace="Testing", attributes=attributes)
    schema_branch.load_schema(schema=SchemaRoot(nodes=[widget]))


def test_purge_deletes_the_node_schemas_that_a_registered_schema_no_longer_uses_when_it_came_with_its_own_cache() -> (
    None
):
    manager = SchemaManager()
    schema_branch = SchemaBranch(cache={}, name="main")
    _load_widget(schema_branch, "name")
    manager.set_schema_branch(name="main", schema=schema_branch)
    registered_schema = manager.get_schema_branch(name="main")
    _load_widget(registered_schema, "name", "color")

    manager.purge_inactive_branches(active_branches=["main"])

    assert set(manager._cache) == set(registered_schema.nodes.values())
    assert set(registered_schema.get(name=WIDGET_KIND).attribute_names) == {"name", "color"}


def test_copy_with_its_own_cache_keeps_its_node_schemas_when_another_schema_is_registered_and_the_registry_purged() -> (
    None
):
    manager = SchemaManager()
    first_schema = SchemaBranch(cache={}, name="main")
    _load_widget(first_schema, "name")
    manager.set_schema_branch(name="main", schema=first_schema)
    copy = manager.get_schema_branch(name="main").duplicate_with_own_cache(name="main")
    second_schema = SchemaBranch(cache={}, name="main")
    _load_widget(second_schema, "name", "color")
    manager.set_schema_branch(name="main", schema=second_schema)

    manager.purge_inactive_branches(active_branches=["main"])

    assert set(copy.get(name=WIDGET_KIND).attribute_names) == {"name"}
    assert set(manager.get_schema_branch(name="main").get(name=WIDGET_KIND).attribute_names) == {"name", "color"}
