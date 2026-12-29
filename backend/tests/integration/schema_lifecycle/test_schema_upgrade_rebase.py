"""A branch that was open when Infrahub was upgraded, through the API: its rebase, the application of it, then its merge."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from infrahub.cli.db import update_core_schema
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.registry import registry
from infrahub.core.schema_change.factory import build_schema_candidate_builder
from infrahub.database.validation import verify_graph
from tests.functional.schema_change.shared import (
    RebaseApplication,
    RebaseStep,
    create_node,
    kind_with,
    load_kinds,
    read_merge_application,
    read_rebase_application,
    stored_branch_status,
    with_renamed_attribute,
)
from tests.helpers.open_branches_at_upgrade import (
    remove_attribute_of_the_core_schema_update,
    upgrade_with_open_branches,
)
from tests.helpers.schema_load import store_default_branch_schema
from tests.helpers.test_app import TestInfrahubApp

if TYPE_CHECKING:
    from infrahub_sdk import InfrahubClient

    from infrahub.database import InfrahubDatabase

BRANCH_NAME = "open-at-the-upgrade"
WIDGET_KIND = "TestingWidget"

NAME: dict[str, Any] = {"name": "name", "kind": "Text", "unique": True}
COLOR: dict[str, Any] = {"name": "color", "kind": "Text", "optional": True}
SIZE: dict[str, Any] = {"name": "size", "kind": "Number", "optional": True, "default_value": 3}
HEIGHT: dict[str, Any] = {"name": "height", "kind": "Number", "optional": True, "default_value": 5}
WEIGHT: dict[str, Any] = {"name": "weight", "kind": "Number", "optional": True, "default_value": 7}
DEPTH: dict[str, Any] = {"name": "depth", "kind": "Number", "optional": True, "default_value": 9}

BEFORE_THE_BRANCH = "of-the-default-branch-before-the-branch"
AFTER_THE_BRANCH = "of-the-default-branch-after-the-branch"
OF_THE_BRANCH = "of-the-branch"

WIDGETS_OF_BOTH_BRANCHES: dict[str, dict[str, Any]] = {
    name: {"paint": paint, "size": 3, "height": 5, "weight": 7, "depth": 9}
    for name, paint in ((BEFORE_THE_BRANCH, "red"), (AFTER_THE_BRANCH, "green"), (OF_THE_BRANCH, "blue"))
}
"""The value of each attribute except the name of each widget, once the schema changes of both branches are applied."""


SCHEMA_CHANGES_QUERY = """
query {
  InfrahubSchemaChange {
    edges { node { name source } }
  }
}
"""


async def _read_name_of_the_core_schema_update(client: InfrahubClient) -> str:
    """Return the name of the one schema change of the default branch that updated the core schema."""
    result = await client.execute_graphql(query=SCHEMA_CHANGES_QUERY)
    schema_changes = [edge["node"] for edge in result["InfrahubSchemaChange"]["edges"]]
    [name] = [change["name"] for change in schema_changes if change["source"] == "CORE_SCHEMA_UPDATE"]
    return name


async def _read_widgets(client: InfrahubClient, *, branch_name: str) -> dict[str, dict[str, Any]]:
    """Return the value of every attribute except the name of each widget, by the name of the widget."""
    schema = await client.schema.get(kind=WIDGET_KIND, branch=branch_name, refresh=True)
    return {
        widget.name.value: {name: getattr(widget, name).value for name in schema.attribute_names if name != "name"}
        for widget in await client.all(kind=WIDGET_KIND, branch=branch_name)
    }


class TestRebaseThenMergeOfABranchOpenAtTheUpgrade(TestInfrahubApp):
    """The tests run in order: the first one rebases the branch, and the second one merges it."""

    @pytest.fixture(scope="class")
    async def branch_open_at_the_upgrade(
        self, db: InfrahubDatabase, initialize_registry: None, client: InfrahubClient
    ) -> None:
        """A branch whose schema, and whose default branch's schema, changed before the upgrade and after it.

        Before the upgrade, the default branch renames `color` to `paint` and adds `size`, and the branch adds `weight`.
        The upgrade then updates the core schema. After it, the default branch adds `height` and the branch adds `depth`.
        """
        main = registry.default_branch
        remove_attribute_of_the_core_schema_update(schema_branch=registry.schema.get_schema_branch(name=main))
        await store_default_branch_schema(db=db)
        await load_kinds(client, kind_with("Widget", NAME, COLOR), branch_name=main)
        await create_node(client, WIDGET_KIND, name=BEFORE_THE_BRANCH, color="red")
        await client.branch.create(branch_name=BRANCH_NAME)

        renamed = with_renamed_attribute(kind_with("Widget", COLOR), branch_name=main, name="color", new_name="paint")
        await load_kinds(client, renamed, branch_name=main)
        await load_kinds(client, kind_with("Widget", SIZE), branch_name=main)
        await create_node(client, WIDGET_KIND, name=AFTER_THE_BRANCH, paint="green")
        await load_kinds(client, kind_with("Widget", WEIGHT), branch_name=BRANCH_NAME)
        await create_node(client, WIDGET_KIND, branch_name=BRANCH_NAME, name=OF_THE_BRANCH, color="blue")

        await upgrade_with_open_branches(
            db=db,
            default_branch=registry.get_branch_from_registry(branch=main),
            branches=[registry.get_branch_from_registry(branch=BRANCH_NAME)],
        )
        await update_core_schema(db=db, candidate_builder=build_schema_candidate_builder(), initialize=False)

        await load_kinds(client, kind_with("Widget", HEIGHT), branch_name=main)
        await load_kinds(client, kind_with("Widget", DEPTH), branch_name=BRANCH_NAME)

    async def test_rebase_applies_the_built_and_the_stored_schema_changes_of_both_branches_in_order(
        self, db: InfrahubDatabase, client: InfrahubClient, branch_open_at_the_upgrade: None
    ) -> None:
        """The schema changes built for the default branch have no version, because the default branch does not store them."""
        assert await stored_branch_status(db, BRANCH_NAME) is BranchStatus.NEED_UPGRADE_REBASE

        assert await client.branch.rebase(branch_name=BRANCH_NAME)

        assert await read_rebase_application(client, BRANCH_NAME) == RebaseApplication(
            type="REBASE",
            status="APPLIED",
            target_branch=BRANCH_NAME,
            source_branch="main",
            error=None,
            steps=[
                RebaseStep(
                    direction="DEFAULT_ON_BRANCH",
                    status="APPLIED",
                    schema_change="main:testingwidget_color_update",
                    migrations=("attribute.name.update schema/TestingWidget/paint/name",),
                ),
                RebaseStep(
                    direction="DEFAULT_ON_BRANCH",
                    status="APPLIED",
                    schema_change="main:testingwidget_size_add",
                    migrations=("node.attribute.add schema/TestingWidget/size",),
                ),
                RebaseStep(
                    direction="DEFAULT_ON_BRANCH",
                    status="APPLIED",
                    schema_change=f"main:{await _read_name_of_the_core_schema_update(client)}",
                    migrations=("node.attribute.add schema/BuiltinTag/description",),
                ),
                RebaseStep(
                    direction="DEFAULT_ON_BRANCH",
                    status="APPLIED",
                    schema_change="main:00002_testingwidget_height_add",
                    migrations=("node.attribute.add schema/TestingWidget/height",),
                ),
                RebaseStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="APPLIED",
                    schema_change=f"{BRANCH_NAME}:00003_testingwidget_weight_add",
                    migrations=("node.attribute.add schema/TestingWidget/weight",),
                ),
                RebaseStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="APPLIED",
                    schema_change=f"{BRANCH_NAME}:00004_testingwidget_depth_add",
                    migrations=("node.attribute.add schema/TestingWidget/depth",),
                ),
            ],
        )
        assert await stored_branch_status(db, BRANCH_NAME) is BranchStatus.OPEN
        assert await _read_widgets(client, branch_name=BRANCH_NAME) == WIDGETS_OF_BOTH_BRANCHES
        await verify_graph(db=db)

    async def test_merge_after_the_rebase_applies_the_built_and_the_stored_schema_changes_of_the_branch_only(
        self, db: InfrahubDatabase, client: InfrahubClient, branch_open_at_the_upgrade: None
    ) -> None:
        assert await client.branch.merge(branch_name=BRANCH_NAME)

        merge = await read_merge_application(client=client, db=db, source_branch=BRANCH_NAME)
        assert merge.status == "APPLIED"
        assert [(step.direction, step.schema_change, step.operations) for step in merge.steps] == [
            ("BRANCH_ON_DEFAULT", "main:00003_testingwidget_weight_add", ["ELEMENT_ADD TestingWidget.weight"]),
            ("BRANCH_ON_DEFAULT", "main:00004_testingwidget_depth_add", ["ELEMENT_ADD TestingWidget.depth"]),
        ]
        assert await stored_branch_status(db, BRANCH_NAME) is BranchStatus.MERGED
        assert await _read_widgets(client, branch_name=registry.default_branch) == WIDGETS_OF_BOTH_BRANCHES
        await verify_graph(db=db)
