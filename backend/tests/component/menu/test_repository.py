import pytest
from deepdiff import DeepDiff

from infrahub.core.branch import Branch
from infrahub.core.schema import SchemaRoot
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.database import InfrahubDatabase
from infrahub.menu.menu import default_menu
from infrahub.menu.models import MenuDict, MenuItemDefinition, MenuItemList
from infrahub.menu.repository import MenuRepository


async def test_get_menu(
    menu_repository: MenuRepository,
    default_branch: Branch,
    register_core_models_schema: SchemaRoot,
    menu_fixture_01: list[MenuItemDefinition],
) -> None:
    existing_menu = await menu_repository.get_menu()

    assert sorted(existing_menu.data.keys()) == [
        "BuiltinDeployment",
        "BuiltinIPAM",
        "BuiltinOther",
        "BuiltinProposedChanges",
    ]
    assert existing_menu.data["BuiltinDeployment"].id
    assert existing_menu.data["BuiltinDeployment"].children["BuiltinArtifactMenu"]
    assert existing_menu.data["BuiltinDeployment"].children["BuiltinArtifactMenu"].id
    assert existing_menu.data["BuiltinDeployment"].children["BuiltinArtifactMenu"].children["BuiltinArtifact"]
    assert existing_menu.data["BuiltinDeployment"].children["BuiltinArtifactMenu"].children["BuiltinArtifact"].id


async def test_update_menu_small_dataset(
    menu_repository: MenuRepository,
    default_branch: Branch,
    register_core_models_schema: SchemaRoot,
    menu_fixture_11_data: list[MenuItemDefinition],
    menu_fixture_12_data: list[MenuItemDefinition],
) -> None:
    await menu_repository.create_menu(menu=menu_fixture_11_data)

    menu_nodes = await menu_repository.get_menu_db()
    existing_menu = await menu_repository.get_menu(nodes=menu_nodes)

    initial_menu_dict = MenuDict.from_definition_list(menu_fixture_12_data)

    await menu_repository.update_menu(
        existing_menu=existing_menu,
        new_menu=initial_menu_dict,
        menu_nodes=menu_nodes,
    )

    menu_after = await menu_repository.get_menu()

    diff = DeepDiff(initial_menu_dict.to_rest().sections["object"], menu_after.to_rest().sections["object"])
    assert diff == {}


async def test_update_menu_default_menu(
    menu_repository: MenuRepository,
    default_branch: Branch,
    register_core_models_schema: SchemaRoot,
    menu_fixture_02_data: list[MenuItemDefinition],
) -> None:
    await menu_repository.create_menu(menu=menu_fixture_02_data)

    menu_nodes = await menu_repository.get_menu_db()
    existing_menu = await menu_repository.get_menu(nodes=menu_nodes)

    default_menu_dict = MenuDict.from_definition_list(default_menu)

    await menu_repository.update_menu(
        existing_menu=existing_menu,
        new_menu=default_menu_dict,
        menu_nodes=menu_nodes,
    )

    menu_after = await menu_repository.get_menu()

    diff = DeepDiff(default_menu_dict.to_rest().sections["object"], menu_after.to_rest().sections["object"])
    assert diff == {}


def _menu_with_collapsed_group(collapsed: bool) -> list[MenuItemDefinition]:
    return [
        MenuItemDefinition(
            namespace="Builtin",
            name="Parent",
            label="Parent",
            children=[
                MenuItemDefinition(
                    namespace="Builtin",
                    name="Group",
                    label="Group",
                    collapsed=collapsed,
                    children=[MenuItemDefinition(namespace="Builtin", name="Leaf", label="Leaf")],
                ),
                MenuItemDefinition(namespace="Builtin", name="Sibling", label="Sibling"),
            ],
        )
    ]


def _object_section_parent(menu: MenuDict) -> MenuItemList:
    return next(item for item in menu.to_rest().sections["object"] if item.name == "Parent")


class TestMenuCollapsed:
    @pytest.fixture(scope="class")
    async def menu_repository_with_collapsed_group(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> MenuRepository:
        menu_repository = MenuRepository(db=db)
        await menu_repository.create_menu(menu=_menu_with_collapsed_group(collapsed=True))
        return menu_repository

    async def test_create_menu_stores_collapsed(self, menu_repository_with_collapsed_group: MenuRepository) -> None:
        parent = _object_section_parent(await menu_repository_with_collapsed_group.get_menu())

        children = {child.name: child for child in parent.children}
        assert parent.collapsed is False
        assert children["Group"].collapsed is True
        assert children["Group"].children[0].collapsed is False
        assert children["Sibling"].collapsed is False

    async def test_update_menu_applies_collapsed_change(
        self, menu_repository_with_collapsed_group: MenuRepository
    ) -> None:
        menu_nodes = await menu_repository_with_collapsed_group.get_menu_db()
        existing_menu = await menu_repository_with_collapsed_group.get_menu(nodes=menu_nodes)

        await menu_repository_with_collapsed_group.update_menu(
            existing_menu=existing_menu,
            new_menu=MenuDict.from_definition_list(_menu_with_collapsed_group(collapsed=False)),
            menu_nodes=menu_nodes,
        )

        parent = _object_section_parent(await menu_repository_with_collapsed_group.get_menu())
        group = next(child for child in parent.children if child.name == "Group")
        assert group.collapsed is False


async def test_update_menu_applies_permissions_change(
    menu_repository: MenuRepository,
    default_branch: Branch,
    register_core_models_schema: SchemaRoot,
) -> None:
    await menu_repository.create_menu(menu=[MenuItemDefinition(namespace="Builtin", name="Admin", label="Admin")])
    menu_nodes = await menu_repository.get_menu_db()
    existing_menu = await menu_repository.get_menu(nodes=menu_nodes)

    await menu_repository.update_menu(
        existing_menu=existing_menu,
        new_menu=MenuDict.from_definition_list(
            [
                MenuItemDefinition(
                    namespace="Builtin", name="Admin", label="Admin", permissions=["global:super_admin:allow_all"]
                )
            ]
        ),
        menu_nodes=menu_nodes,
    )

    menu_after = await menu_repository.get_menu()
    assert menu_after.data["BuiltinAdmin"].permissions == ["global:super_admin:allow_all"]
