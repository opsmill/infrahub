from __future__ import annotations

from dataclasses import dataclass
from operator import itemgetter
from typing import TYPE_CHECKING, Any

import pytest
from infrahub_sdk.exceptions import GraphQLError

from infrahub.cli.db import mark_branches_needing_rebase
from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.registry import registry
from infrahub.core.schema.constants import INTERNAL_SCHEMA_NODE_KINDS
from infrahub.core.schema_change.constants import (
    SCHEMA_CHANGE_HISTORY_MAX_LIMIT,
    SCHEMA_CHANGE_OPERATIONS_MAX_LIMIT,
)
from infrahub.core.schema_change.factory import build_schema_change_repository
from infrahub.database.validation import verify_graph
from tests.helpers.schema_load import store_default_branch_schema
from tests.helpers.test_app import TestInfrahubApp

from .shared import (
    MergeApplication,
    MergeMigration,
    MergeStep,
    MergeValidation,
    attribute_names,
    attribute_values,
    create_node,
    kind_with,
    load_kinds,
    merge_refusal,
    read_merge_application,
    stored_attribute_names,
    stored_branch_status,
    with_attribute,
    with_renamed_attribute,
)

if TYPE_CHECKING:
    from infrahub_sdk import InfrahubClient
    from infrahub_sdk.node import InfrahubNode

    from infrahub.database import InfrahubDatabase

GRAPH_VERSION_BEFORE_THE_UPGRADE = 84
"""A graph version lower than the one from which a schema load stores its schema change."""

RECORD_DELETION_BATCH_SIZE = 100

RACK_KIND = "TestingRack"

TEXT: dict[str, Any] = {"kind": "Text", "optional": True}
NAME: dict[str, Any] = {"name": "name", "kind": "Text", "unique": True}

RACK = kind_with("Rack", NAME)

SHELF_KIND = "TestingShelf"
SHELF = kind_with("Shelf", NAME, {"name": "color", **TEXT})

BRANCH_WITH_ADDITIONS = "open-with-additions"
BRANCH_WITH_RENAME = "open-with-rename"

SCHEMA_CHANGES_QUERY = f"""
query {{
  InfrahubSchemaChange(limit: {SCHEMA_CHANGE_HISTORY_MAX_LIMIT}) {{
    edges {{
      node {{
        name
        source
        status
        version
        operations(limit: {SCHEMA_CHANGE_OPERATIONS_MAX_LIMIT}) {{
          edges {{ node {{ position operation_type kind element_name property_name }} }}
        }}
      }}
    }}
  }}
}}
"""


@dataclass(frozen=True)
class StoredSchemaChange:
    name: str
    source: str
    operations: list[str]
    """Each operation as `<TYPE> <kind>[.<element>][.<property>]`, in the order of position."""

    status: str = "APPLIED"


async def _schema_changes(client: InfrahubClient, branch_name: str) -> list[StoredSchemaChange]:
    """Return the schema changes that the history of a branch lists, in the order of their version."""
    result = await client.execute_graphql(query=SCHEMA_CHANGES_QUERY, branch_name=branch_name)
    nodes = sorted((edge["node"] for edge in result["InfrahubSchemaChange"]["edges"]), key=itemgetter("version"))
    return [
        StoredSchemaChange(
            name=node["name"],
            source=node["source"],
            status=node["status"],
            operations=[
                " ".join(
                    [
                        operation["operation_type"],
                        ".".join(
                            name
                            for name in (operation["kind"], operation["element_name"], operation["property_name"])
                            if name is not None
                        ),
                    ]
                )
                for operation in sorted(
                    (edge["node"] for edge in node["operations"]["edges"]),
                    key=itemgetter("position"),
                )
            ],
        )
        for node in nodes
    ]


def _without_ids(definition: Any) -> Any:
    """Return a definition of a kind without the IDs of its vertices, which each branch gives on its own."""
    if isinstance(definition, dict):
        return {
            key: _without_ids(value) for key, value in definition.items() if key not in {"id", "source_attribute_id"}
        }
    if isinstance(definition, list):
        return [_without_ids(item) for item in definition]
    return definition


async def _stored_rack(db: InfrahubDatabase, branch_name: str) -> dict[str, Any]:
    """Return the definition of the rack as the database stores it for a branch, with its elements by name."""
    branch = registry.get_branch_from_registry(branch=branch_name)
    stored_schema = await registry.schema.load_schema_from_db(db=db, branch=branch)
    definition = _without_ids(stored_schema.get(name=RACK_KIND, duplicate=False).model_dump())
    for section in ("attributes", "relationships"):
        definition[section] = {element["name"]: element for element in definition[section]}
    return definition


async def _node_on_branch(client: InfrahubClient, kind: str, name: str, *, branch_name: str) -> InfrahubNode:
    """Return the node of a kind that has this name, read with the schema that the branch has now."""
    await client.schema.get(kind=kind, branch=branch_name, refresh=True)
    return await client.get(kind=kind, name__value=name, branch=branch_name)


async def _upgrade_with_open_branch(db: InfrahubDatabase, branch_name: str) -> None:
    """Give the database the state that an upgrade leaves when the version before it stored no schema change for a schema load."""
    records = build_schema_change_repository(db=db)
    for name in (registry.default_branch, branch_name):
        await records.delete_branch_schema_changes(branch=name, batch_size=RECORD_DELETION_BATCH_SIZE)
    branch = await Branch.get_by_name(db=db, name=branch_name)
    branch.graph_version = GRAPH_VERSION_BEFORE_THE_UPGRADE
    await branch.save(db=db)
    marked = await mark_branches_needing_rebase(db=db)
    assert branch_name in {branch.name for branch in marked}


class TestMergeOfABranchThatWasOpenAtTheUpgrade(TestInfrahubApp):
    """Merge of a branch that changed its schema before the upgrade from a version that stored no schema change."""

    @pytest.fixture(scope="class")
    async def stored_default_branch_schema(self, db: InfrahubDatabase, initialize_registry: None) -> None:
        await store_default_branch_schema(db=db)

    @pytest.fixture(scope="class")
    async def branch_open_at_the_upgrade(
        self, db: InfrahubDatabase, stored_default_branch_schema: None, client: InfrahubClient
    ) -> str:
        """A branch with a schema change from before the upgrade, which stored no schema change and marked the branch for a rebase."""
        default_branch = registry.default_branch
        await load_kinds(client, RACK, branch_name=default_branch)
        await create_node(client, RACK_KIND, name="rack-1")

        additions = await client.branch.create(branch_name=BRANCH_WITH_ADDITIONS)
        await load_kinds(
            client, with_attribute(RACK, name="height", kind="Number", optional=True), branch_name=additions.name
        )
        await create_node(client, RACK_KIND, branch_name=additions.name, name="rack-2", height=42)

        await create_node(client, RACK_KIND, name="rack-3")

        await _upgrade_with_open_branch(db, additions.name)
        return additions.name

    @pytest.fixture(scope="class")
    async def branch_with_a_rename_open_at_the_upgrade(
        self, db: InfrahubDatabase, stored_default_branch_schema: None, client: InfrahubClient
    ) -> str:
        """A branch that renamed an attribute before the upgrade, from a default branch that has not changed its schema since."""
        await load_kinds(client, SHELF, branch_name=registry.default_branch)
        for name in ("shelf-1", "shelf-2"):
            await create_node(client, SHELF_KIND, name=name, color="red")

        rename = await client.branch.create(branch_name=BRANCH_WITH_RENAME)
        renamed_shelf = with_renamed_attribute(SHELF, branch_name=rename.name, name="color", new_name="paint")
        await load_kinds(client, renamed_shelf, branch_name=rename.name)
        await create_node(client, SHELF_KIND, branch_name=rename.name, name="shelf-3", paint="blue")
        shelf_2 = await _node_on_branch(client, SHELF_KIND, "shelf-2", branch_name=rename.name)
        shelf_2.paint.value = "green"
        await shelf_2.save()

        await create_node(client, SHELF_KIND, name="shelf-4", color="red")

        await _upgrade_with_open_branch(db, rename.name)
        return rename.name

    @pytest.mark.xfail(
        strict=True,
        raises=pytest.RaisesExc(
            GraphQLError,
            match=(
                r"the final check failed\. The stored schema differs from the planned schema for: "
                r"'ProfileTestingRack', 'TestingRack'\. The rebase was rolled back"
            ),
        ),
        reason=(
            "a rebase plans the schema of the branch from its stored schema changes, and the version before the "
            "upgrade stored none, so the plan lacks the attribute that the branch added before the upgrade"
        ),
    )
    async def test_branch_that_the_upgrade_marked_is_refused_then_merges_its_schema_as_one_schema_change_after_the_rebase(
        self, db: InfrahubDatabase, client: InfrahubClient, branch_open_at_the_upgrade: str
    ) -> None:
        branch_name = branch_open_at_the_upgrade
        assert await stored_branch_status(db, branch_name) == BranchStatus.NEED_UPGRADE_REBASE
        assert await _schema_changes(client, registry.default_branch) == []

        messages = await merge_refusal(client, branch_name)

        assert messages == ["Cannot merge branch 'open-with-additions' with status 'NEED_UPGRADE_REBASE'"]
        assert await stored_branch_status(db, branch_name) == BranchStatus.NEED_UPGRADE_REBASE
        assert sorted(await attribute_values(db, RACK_KIND)) == ["rack-1", "rack-3"]

        rack = with_attribute(
            with_attribute(RACK, name="height", kind="Number", optional=True), name="position", **TEXT
        )
        await load_kinds(client, rack, branch_name=branch_name)
        rack_2 = await _node_on_branch(client, RACK_KIND, "rack-2", branch_name=branch_name)
        rack_2.position.value = "A1"
        await rack_2.save()
        assert await _schema_changes(client, branch_name) == [
            StoredSchemaChange(
                name="00001_testingrack_position_add", source="USER", operations=["ELEMENT_ADD TestingRack.position"]
            )
        ]

        assert await client.branch.rebase(branch_name=branch_name)

        assert await stored_branch_status(db, branch_name) == BranchStatus.OPEN
        assert await _schema_changes(client, branch_name) == [
            StoredSchemaChange(
                name="00001_testingrack_height_add_and_1_more",
                source="UPGRADE",
                operations=["ELEMENT_ADD TestingRack.height", "ELEMENT_ADD TestingRack.position"],
            )
        ]
        branch_rack = await _stored_rack(db, branch_name)
        await create_node(client, RACK_KIND, name="rack-4")

        await client.branch.merge(branch_name=branch_name)

        assert await read_merge_application(client=client, db=db, source_branch=branch_name) == MergeApplication(
            status="APPLIED",
            steps=[
                MergeStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="APPLIED",
                    schema_change="main:00001_testingrack_height_add_and_1_more",
                    operations=["ELEMENT_ADD TestingRack.height", "ELEMENT_ADD TestingRack.position"],
                    # The rack that the default branch created after the rebase of the branch.
                    migrations=[
                        MergeMigration(name="node.attribute.add", path="schema/TestingRack/height", nbr_nodes=1),
                        MergeMigration(name="node.attribute.add", path="schema/TestingRack/position", nbr_nodes=1),
                    ],
                )
            ],
            final_validations=[
                MergeValidation(constraint_name="node.attribute.add", path="schema/TestingRack/height"),
                MergeValidation(constraint_name="node.attribute.add", path="schema/TestingRack/position"),
            ],
        )
        assert await _stored_rack(db, registry.default_branch) == branch_rack
        assert attribute_names(RACK_KIND) == ["height", "name", "position"]
        assert await attribute_values(db, RACK_KIND) == {
            "rack-1": {"height": None, "position": None},
            "rack-2": {"height": 42, "position": "A1"},
            "rack-3": {"height": None, "position": None},
            "rack-4": {"height": None, "position": None},
        }
        assert await stored_branch_status(db, branch_name) == BranchStatus.MERGED
        await verify_graph(db=db, kinds=[RACK_KIND, *INTERNAL_SCHEMA_NODE_KINDS])

    @pytest.mark.xfail(
        strict=True,
        raises=pytest.RaisesExc(
            AssertionError, match=r"^After the merge, the default branch has the attributes \['color', 'name'\]"
        ),
        reason=(
            "neither branch has a stored schema change, so the rebase has no step and stores no schema change for the "
            "rename from before the upgrade, and the merge leaves the attribute out of the schema of the default branch"
        ),
    )
    async def test_rename_from_before_the_upgrade_reaches_the_default_branch_when_the_rebase_has_no_stored_schema_change(
        self, db: InfrahubDatabase, client: InfrahubClient, branch_with_a_rename_open_at_the_upgrade: str
    ) -> None:
        branch_name = branch_with_a_rename_open_at_the_upgrade
        assert await client.branch.rebase(branch_name=branch_name)
        assert await stored_branch_status(db, branch_name) == BranchStatus.OPEN

        await client.branch.merge(branch_name=branch_name)

        assert await stored_branch_status(db, branch_name) == BranchStatus.MERGED
        merged_names = attribute_names(SHELF_KIND)
        assert merged_names == ["name", "paint"], (
            f"After the merge, the default branch has the attributes {merged_names}"
        )
        assert await stored_attribute_names(db, SHELF_KIND) == ["name", "paint"]
        assert await attribute_values(db, SHELF_KIND) == {
            "shelf-1": {"paint": "red"},
            "shelf-2": {"paint": "green"},
            "shelf-3": {"paint": "blue"},
            "shelf-4": {"paint": "red"},
        }
        await verify_graph(db=db, kinds=[SHELF_KIND, *INTERNAL_SCHEMA_NODE_KINDS])
