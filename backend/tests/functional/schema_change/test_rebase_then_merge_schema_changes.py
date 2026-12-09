from __future__ import annotations

from dataclasses import dataclass
from operator import itemgetter
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.cli.db import mark_branches_needing_rebase, trigger_rebase_branches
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
    with_attribute_property,
    with_renamed_attribute,
)

if TYPE_CHECKING:
    from infrahub_sdk import InfrahubClient
    from infrahub_sdk.node import InfrahubNode

    from infrahub.database import InfrahubDatabase

GRAPH_VERSION_BEFORE_THE_UPGRADE = 84
"""A graph version lower than the one from which a schema load stores its schema change."""

RECORD_DELETION_BATCH_SIZE = 100

GENERIC_DEVICE_KIND = "TestingGenericDevice"
PHYSICAL_DEVICE_KIND = "TestingPhysicalDevice"
VIRTUAL_DEVICE_KIND = "TestingVirtualDevice"
RACK_KIND = "TestingRack"
LINE_CARD_KIND = "TestingLineCard"
TESTING_KINDS = [GENERIC_DEVICE_KIND, PHYSICAL_DEVICE_KIND, VIRTUAL_DEVICE_KIND, RACK_KIND, LINE_CARD_KIND]

TEXT: dict[str, Any] = {"kind": "Text", "optional": True}
NAME: dict[str, Any] = {"name": "name", "kind": "Text", "unique": True}

GENERIC_DEVICE = kind_with("GenericDevice", NAME, {"name": "model", **TEXT})
PHYSICAL_DEVICE: dict[str, Any] = {
    **kind_with("PhysicalDevice", {"name": "serial", **TEXT}),
    "inherit_from": [GENERIC_DEVICE_KIND],
}
VIRTUAL_DEVICE: dict[str, Any] = {
    **kind_with("VirtualDevice", {"name": "hypervisor", **TEXT}),
    "inherit_from": [GENERIC_DEVICE_KIND],
}
RACK = kind_with("Rack", NAME)
LINE_CARD = kind_with("LineCard", NAME, {"name": "serial", **TEXT})

BRANCH_WITH_DATA_ONLY = "open-with-data-only"
BRANCH_WITH_ADDITIONS = "open-with-additions"
BRANCH_WITH_RENAME_THEN_KIND = "open-with-rename-then-kind"
BRANCH_WITH_ASSET_TAG = "open-with-asset-tag"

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


async def _stored_kinds(db: InfrahubDatabase, branch_name: str) -> dict[str, Any]:
    """Return the definition of each kind of the module as the database stores it for a branch, with its elements by name."""
    branch = registry.get_branch_from_registry(branch=branch_name)
    stored_schema = await registry.schema.load_schema_from_db(db=db, branch=branch)
    definitions: dict[str, Any] = {}
    for kind in TESTING_KINDS:
        definition = _without_ids(stored_schema.get(name=kind, duplicate=False).model_dump())
        for section in ("attributes", "relationships"):
            definition[section] = {element["name"]: element for element in definition[section]}
        definitions[kind] = definition
    return definitions


async def _node_on_branch(client: InfrahubClient, kind: str, name: str, *, branch_name: str) -> InfrahubNode:
    """Return the node of a kind that has this name, read with the schema that the branch has now."""
    await client.schema.get(kind=kind, branch=branch_name, refresh=True)
    return await client.get(kind=kind, name__value=name, branch=branch_name)


async def _rebase_as_the_upgrade_does(db: InfrahubDatabase, branch_name: str) -> None:
    """Rebase a branch the way the upgrade command rebases a branch that it marked, which reports a failure and raises none."""
    branch = await Branch.get_by_name(db=db, name=branch_name)
    await trigger_rebase_branches(db=db, branches=[branch])


class TestMergeOfBranchesThatWereOpenAtTheUpgrade(TestInfrahubApp):
    """Merges of branches that changed before the upgrade from a version that stored no schema change.

    The scenarios run in the order written: each merge changes the default branch that the next branch is rebased
    on, and the version of a schema change counts the schema changes stored before it. The branch that renames an
    attribute is merged last, so that no branch is rebased after a rename on the default branch.
    """

    @pytest.fixture(scope="class")
    async def branches_open_at_the_upgrade(
        self, db: InfrahubDatabase, initialize_registry: None, client: InfrahubClient
    ) -> list[str]:
        """Four branches with changes from before the upgrade, which stored no schema change and marked each branch for a rebase."""
        await store_default_branch_schema(db=db)
        default_branch = registry.default_branch
        await load_kinds(
            client,
            PHYSICAL_DEVICE,
            VIRTUAL_DEVICE,
            RACK,
            LINE_CARD,
            branch_name=default_branch,
            generics=[GENERIC_DEVICE],
        )
        for name, model, serial in (("edge-1", "MX204", "S1"), ("edge-2", "MX304", "S2")):
            await create_node(client, PHYSICAL_DEVICE_KIND, name=name, model=model, serial=serial)
        await create_node(client, VIRTUAL_DEVICE_KIND, name="vm-1", model="vMX", hypervisor="kvm")
        await create_node(client, RACK_KIND, name="rack-1")
        await create_node(client, LINE_CARD_KIND, name="card-1", serial="LC1")

        data_only = await client.branch.create(branch_name=BRANCH_WITH_DATA_ONLY)
        await create_node(client, PHYSICAL_DEVICE_KIND, branch_name=data_only.name, name="edge-3", serial="S3")
        edge_1 = await _node_on_branch(client, PHYSICAL_DEVICE_KIND, "edge-1", branch_name=data_only.name)
        edge_1.model.value = "MX204-R"
        await edge_1.save()

        additions = await client.branch.create(branch_name=BRANCH_WITH_ADDITIONS)
        await load_kinds(
            client, with_attribute(RACK, name="height", kind="Number", optional=True), branch_name=additions.name
        )
        await create_node(client, RACK_KIND, branch_name=additions.name, name="rack-2", height=42)

        rename_then_kind = await client.branch.create(branch_name=BRANCH_WITH_RENAME_THEN_KIND)
        with_serial_number = with_renamed_attribute(
            LINE_CARD, branch_name=rename_then_kind.name, name="serial", new_name="serial_number"
        )
        await load_kinds(client, with_serial_number, branch_name=rename_then_kind.name)
        await load_kinds(
            client,
            with_attribute_property(with_serial_number, "serial_number", kind="TextArea"),
            branch_name=rename_then_kind.name,
        )
        await create_node(client, LINE_CARD_KIND, branch_name=rename_then_kind.name, name="card-2", serial_number="LC2")

        asset_tag = await client.branch.create(branch_name=BRANCH_WITH_ASSET_TAG)
        await load_kinds(
            client,
            branch_name=asset_tag.name,
            generics=[with_attribute(GENERIC_DEVICE, name="asset_tag", **TEXT)],
        )
        await create_node(client, PHYSICAL_DEVICE_KIND, branch_name=asset_tag.name, name="edge-4", asset_tag="A-4")
        await create_node(
            client, VIRTUAL_DEVICE_KIND, branch_name=asset_tag.name, name="vm-2", hypervisor="esxi", asset_tag="V-2"
        )
        edge_2 = await _node_on_branch(client, PHYSICAL_DEVICE_KIND, "edge-2", branch_name=asset_tag.name)
        edge_2.asset_tag.value = "A-2"
        await edge_2.save()

        await create_node(client, PHYSICAL_DEVICE_KIND, name="edge-5", serial="S5")
        await create_node(client, VIRTUAL_DEVICE_KIND, name="vm-3", hypervisor="kvm")
        await create_node(client, RACK_KIND, name="rack-3")
        await create_node(client, LINE_CARD_KIND, name="card-3", serial="LC3")

        branch_names = [data_only.name, additions.name, rename_then_kind.name, asset_tag.name]
        records = build_schema_change_repository(db=db)
        # The version before the upgrade stored no schema change for a schema load.
        for branch_name in (default_branch, *branch_names):
            await records.delete_branch_schema_changes(branch=branch_name, batch_size=RECORD_DELETION_BATCH_SIZE)
        for branch_name in branch_names:
            branch = await Branch.get_by_name(db=db, name=branch_name)
            branch.graph_version = GRAPH_VERSION_BEFORE_THE_UPGRADE
            await branch.save(db=db)
        marked = await mark_branches_needing_rebase(db=db)
        assert sorted(branch.name for branch in marked) == sorted(branch_names)
        return branch_names

    async def test_merge_of_a_branch_that_the_upgrade_marked_is_refused_until_its_rebase(
        self, db: InfrahubDatabase, client: InfrahubClient, branches_open_at_the_upgrade: list[str]
    ) -> None:
        assert {
            branch_name: await stored_branch_status(db, branch_name) for branch_name in branches_open_at_the_upgrade
        } == {
            BRANCH_WITH_DATA_ONLY: BranchStatus.NEED_UPGRADE_REBASE,
            BRANCH_WITH_ADDITIONS: BranchStatus.NEED_UPGRADE_REBASE,
            BRANCH_WITH_RENAME_THEN_KIND: BranchStatus.NEED_UPGRADE_REBASE,
            BRANCH_WITH_ASSET_TAG: BranchStatus.NEED_UPGRADE_REBASE,
        }
        assert await _schema_changes(client, registry.default_branch) == []

        messages = await merge_refusal(client, BRANCH_WITH_DATA_ONLY)

        assert messages == ["Cannot merge branch 'open-with-data-only' with status 'NEED_UPGRADE_REBASE'"]
        assert await stored_branch_status(db, BRANCH_WITH_DATA_ONLY) == BranchStatus.NEED_UPGRADE_REBASE
        assert sorted(await attribute_values(db, PHYSICAL_DEVICE_KIND)) == ["edge-1", "edge-2", "edge-5"]

    async def test_branch_without_schema_change_merges_its_data_after_the_rebase_of_the_upgrade(
        self, db: InfrahubDatabase, client: InfrahubClient, branches_open_at_the_upgrade: list[str]
    ) -> None:
        await _rebase_as_the_upgrade_does(db, BRANCH_WITH_DATA_ONLY)
        assert await stored_branch_status(db, BRANCH_WITH_DATA_ONLY) == BranchStatus.OPEN
        assert await _schema_changes(client, BRANCH_WITH_DATA_ONLY) == []

        await client.branch.merge(branch_name=BRANCH_WITH_DATA_ONLY)

        assert await attribute_values(db, PHYSICAL_DEVICE_KIND) == {
            "edge-1": {"model": "MX204-R", "serial": "S1"},
            "edge-2": {"model": "MX304", "serial": "S2"},
            "edge-3": {"model": None, "serial": "S3"},
            "edge-5": {"model": None, "serial": "S5"},
        }
        assert await stored_branch_status(db, BRANCH_WITH_DATA_ONLY) == BranchStatus.MERGED
        assert await _schema_changes(client, registry.default_branch) == []
        await verify_graph(db=db, kinds=[PHYSICAL_DEVICE_KIND, *INTERNAL_SCHEMA_NODE_KINDS])

    async def test_schema_loaded_before_and_after_the_upgrade_merges_as_one_schema_change_after_the_rebase(
        self, db: InfrahubDatabase, client: InfrahubClient, branches_open_at_the_upgrade: list[str]
    ) -> None:
        branch_name = BRANCH_WITH_ADDITIONS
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
        branch_kinds = await _stored_kinds(db, branch_name)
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
        assert await _stored_kinds(db, registry.default_branch) == branch_kinds
        assert attribute_names(RACK_KIND) == ["height", "name", "position"]
        assert await attribute_values(db, RACK_KIND) == {
            "rack-1": {"height": None, "position": None},
            "rack-2": {"height": 42, "position": "A1"},
            "rack-3": {"height": None, "position": None},
            "rack-4": {"height": None, "position": None},
        }
        assert await stored_branch_status(db, branch_name) == BranchStatus.MERGED
        await verify_graph(db=db, kinds=[RACK_KIND, *INTERNAL_SCHEMA_NODE_KINDS])

    async def test_attribute_added_to_a_generic_before_the_upgrade_reaches_the_kinds_that_inherit_it_on_the_default_branch(
        self, db: InfrahubDatabase, client: InfrahubClient, branches_open_at_the_upgrade: list[str]
    ) -> None:
        branch_name = BRANCH_WITH_ASSET_TAG
        await _rebase_as_the_upgrade_does(db, branch_name)
        assert await stored_branch_status(db, branch_name) == BranchStatus.OPEN
        assert await _schema_changes(client, branch_name) == [
            StoredSchemaChange(
                name="00002_testinggenericdevice_asset_tag_add",
                source="UPGRADE",
                operations=["ELEMENT_ADD TestingGenericDevice.asset_tag"],
            )
        ]
        await create_node(client, PHYSICAL_DEVICE_KIND, name="edge-6", serial="S6")
        await create_node(client, VIRTUAL_DEVICE_KIND, name="vm-4", hypervisor="kvm")

        await client.branch.merge(branch_name=branch_name)

        assert await read_merge_application(client=client, db=db, source_branch=branch_name) == MergeApplication(
            status="APPLIED",
            steps=[
                MergeStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="APPLIED",
                    schema_change="main:00002_testinggenericdevice_asset_tag_add",
                    operations=["ELEMENT_ADD TestingGenericDevice.asset_tag"],
                    # The migration of the generic reaches the two devices that the default branch created after the rebase.
                    migrations=[
                        MergeMigration(
                            name="node.attribute.add", path="schema/TestingGenericDevice/asset_tag", nbr_nodes=2
                        ),
                        MergeMigration(
                            name="node.attribute.add", path="schema/TestingPhysicalDevice/asset_tag", nbr_nodes=0
                        ),
                        MergeMigration(
                            name="node.attribute.add", path="schema/TestingVirtualDevice/asset_tag", nbr_nodes=0
                        ),
                    ],
                ),
            ],
            final_validations=[
                MergeValidation(constraint_name="node.attribute.add", path="schema/TestingGenericDevice/asset_tag"),
                MergeValidation(constraint_name="node.attribute.add", path="schema/TestingPhysicalDevice/asset_tag"),
                MergeValidation(constraint_name="node.attribute.add", path="schema/TestingVirtualDevice/asset_tag"),
            ],
        )
        assert attribute_names(GENERIC_DEVICE_KIND) == ["asset_tag", "model", "name"]
        for kind, names in (
            (PHYSICAL_DEVICE_KIND, ["asset_tag", "model", "name", "serial"]),
            (VIRTUAL_DEVICE_KIND, ["asset_tag", "hypervisor", "model", "name"]),
        ):
            assert attribute_names(kind) == names
            assert await stored_attribute_names(db, kind) == names
        assert await attribute_values(db, PHYSICAL_DEVICE_KIND) == {
            "edge-1": {"model": "MX204-R", "serial": "S1", "asset_tag": None},
            "edge-2": {"model": "MX304", "serial": "S2", "asset_tag": "A-2"},
            "edge-3": {"model": None, "serial": "S3", "asset_tag": None},
            "edge-4": {"model": None, "serial": None, "asset_tag": "A-4"},
            "edge-5": {"model": None, "serial": "S5", "asset_tag": None},
            "edge-6": {"model": None, "serial": "S6", "asset_tag": None},
        }
        assert await attribute_values(db, VIRTUAL_DEVICE_KIND) == {
            "vm-1": {"model": "vMX", "hypervisor": "kvm", "asset_tag": None},
            "vm-2": {"model": None, "hypervisor": "esxi", "asset_tag": "V-2"},
            "vm-3": {"model": None, "hypervisor": "kvm", "asset_tag": None},
            "vm-4": {"model": None, "hypervisor": "kvm", "asset_tag": None},
        }
        assert await stored_branch_status(db, branch_name) == BranchStatus.MERGED
        await verify_graph(
            db=db, kinds=[GENERIC_DEVICE_KIND, PHYSICAL_DEVICE_KIND, VIRTUAL_DEVICE_KIND, *INTERNAL_SCHEMA_NODE_KINDS]
        )

    async def test_rename_then_change_of_kind_from_before_the_upgrade_merge_as_two_schema_changes(
        self, db: InfrahubDatabase, client: InfrahubClient, branches_open_at_the_upgrade: list[str]
    ) -> None:
        branch_name = BRANCH_WITH_RENAME_THEN_KIND
        await _rebase_as_the_upgrade_does(db, branch_name)
        assert await stored_branch_status(db, branch_name) == BranchStatus.OPEN
        assert await _schema_changes(client, branch_name) == [
            StoredSchemaChange(
                name="00003_testinglinecard_serial_update",
                source="UPGRADE",
                operations=["ELEMENT_PROPERTY TestingLineCard.serial.name"],
            ),
            StoredSchemaChange(
                name="00004_testinglinecard_serial_number_update",
                source="UPGRADE",
                operations=["ELEMENT_PROPERTY TestingLineCard.serial_number.kind"],
            ),
        ]

        await create_node(client, LINE_CARD_KIND, name="card-4", serial="LC4")

        await client.branch.merge(branch_name=branch_name)

        assert await read_merge_application(client=client, db=db, source_branch=branch_name) == MergeApplication(
            status="APPLIED",
            steps=[
                MergeStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="APPLIED",
                    schema_change="main:00003_testinglinecard_serial_update",
                    operations=["ELEMENT_PROPERTY TestingLineCard.serial.name"],
                    # The line card that the default branch created after the rebase of the branch.
                    migrations=[
                        MergeMigration(
                            name="attribute.name.update", path="schema/TestingLineCard/serial_number/name", nbr_nodes=1
                        )
                    ],
                ),
                MergeStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="APPLIED",
                    schema_change="main:00004_testinglinecard_serial_number_update",
                    operations=["ELEMENT_PROPERTY TestingLineCard.serial_number.kind"],
                    # This migration reports no number of nodes.
                    migrations=[
                        MergeMigration(
                            name="attribute.kind.update", path="schema/TestingLineCard/serial_number/kind", nbr_nodes=0
                        )
                    ],
                ),
            ],
            final_validations=[
                MergeValidation(
                    constraint_name="attribute.kind.update", path="schema/TestingLineCard/serial_number/kind"
                ),
                MergeValidation(
                    constraint_name="attribute.name.update", path="schema/TestingLineCard/serial_number/name"
                ),
            ],
        )
        line_card = registry.schema.get(name=LINE_CARD_KIND, branch=registry.default_branch, duplicate=False)
        assert line_card.get_attribute(name="serial_number").kind == "TextArea"
        assert attribute_names(LINE_CARD_KIND) == ["name", "serial_number"]
        assert await stored_attribute_names(db, LINE_CARD_KIND) == ["name", "serial_number"]
        assert await attribute_values(db, LINE_CARD_KIND) == {
            "card-1": {"serial_number": "LC1"},
            "card-2": {"serial_number": "LC2"},
            "card-3": {"serial_number": "LC3"},
            "card-4": {"serial_number": "LC4"},
        }
        assert await stored_branch_status(db, branch_name) == BranchStatus.MERGED
        await verify_graph(db=db, kinds=[LINE_CARD_KIND, *INTERNAL_SCHEMA_NODE_KINDS])
