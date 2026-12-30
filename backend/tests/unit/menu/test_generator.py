import pytest

from infrahub.menu.generator import include_schema_menu
from infrahub.menu.menu import default_menu
from infrahub.menu.models import MenuDict


@pytest.mark.parametrize("has_history", [False, True])
def test_schema_menu_on_a_branch_created_before_upgrade(has_history: bool) -> None:
    menu = MenuDict.from_definition_list(default_menu)
    management = menu.data["BuiltinObjectManagement"]
    group = menu.data.pop("BuiltinSchemaManagement")
    management.children["BuiltinSchema"] = group.children["BuiltinSchema"]
    if has_history:
        management.children["BuiltinSchemaChanges"] = group.children["BuiltinSchemaChanges"]
    management.children["BuiltinSchema"].children["BuiltinTag"] = menu.data["BuiltinOther"].children.pop("BuiltinTag")

    include_schema_menu(menu)

    assert menu.get_item_location("BuiltinTag") == ["BuiltinSchemaManagement", "BuiltinSchema"]
    assert menu.data["BuiltinSchemaManagement"].children["BuiltinSchemaChanges"].path == "/schema-migrations"
    assert menu.get_item_location("BuiltinSchemaChanges") == ["BuiltinSchemaManagement"]
    assert menu.data["BuiltinSchemaManagement"].children["BuiltinStagedSchema"].path == "/staged-schema"
    assert "BuiltinSchema" not in management.children
    assert "BuiltinSchemaChanges" not in management.children
    assert "BuiltinArtifact" in management.children


def test_current_schema_menu_is_preserved() -> None:
    menu = MenuDict.from_definition_list(default_menu)
    group = menu.data["BuiltinSchemaManagement"]

    include_schema_menu(menu)

    assert menu.data["BuiltinSchemaManagement"] is group
