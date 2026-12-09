from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.cli.db import update_core_schema
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.constants import BranchSupportType
from infrahub.core.manager import NodeManager
from infrahub.core.merge.write_blocker import MergeWriteBlocker
from infrahub.core.registry import registry
from infrahub.core.schema import SchemaRoot
from infrahub.core.schema.constants import INTERNAL_SCHEMA_NODE_KINDS
from infrahub.core.schema.definitions.deprecated import deprecated_models
from infrahub.core.schema_change.factory import build_schema_candidate_builder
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
    with_renamed_attribute,
)

if TYPE_CHECKING:
    from infrahub_sdk import InfrahubClient

    from infrahub.database import InfrahubDatabase
    from infrahub.services import InfrahubServices

DEVICE_KIND = "TestingDevice"
MODULE_KIND = "TestingModule"
CABLE_KIND = "TestingCable"
LINK_KIND = "TestingLink"
SCRATCH_KIND = "TestingScratch"
SITE_KIND = "TestingSite"
TAG_KIND = "BuiltinTag"
NAME: dict[str, Any] = {"name": "name", "kind": "Text", "unique": True}
TEXT: dict[str, Any] = {"kind": "Text", "optional": True}
THIRTY_CHARACTERS = "a comment of thirty characters"

DEVICE = kind_with("Device", NAME, {"name": "model", **TEXT}, {"name": "serial", **TEXT}, {"name": "comment", **TEXT})
MODULE = kind_with("Module", NAME)
CABLE = kind_with("Cable", NAME, {"name": "color", **TEXT})
SCRATCH = {**kind_with("Scratch", NAME), "branch": "local"}
SITE = {**kind_with("Site", NAME), "branch": "agnostic"}


@dataclass(frozen=True)
class DefaultBranchDataset:
    """The nodes that the default branch holds before any scenario: one device, one cable, one scratch and one site."""

    device_id: str
    cable_id: str


def _store_the_tag_kind_as_an_older_release_does() -> None:
    """Give the tag kind of the default branch the branch support that the core schema of today changes."""
    schema = registry.schema.get_schema_branch(name=registry.default_branch)
    schema.load_schema(schema=SchemaRoot(**deprecated_models))
    tag = schema.get(name=TAG_KIND, duplicate=True)
    tag.branch = BranchSupportType.AGNOSTIC
    schema.set(name=TAG_KIND, schema=tag)
    schema.process()


async def _devices_with_an_indexed_value(db: InfrahubDatabase, attribute_name: str) -> dict[str, bool]:
    """Return, for each device of the default branch that holds a value for the attribute, whether the value is stored with an index."""
    results = await db.execute_query(
        query="""
        MATCH (device:TestingDevice)-[has_attribute:HAS_ATTRIBUTE]->(:Attribute {name: $attribute_name})
            -[has_value:HAS_VALUE]->(value:AttributeValue)
        WHERE all(edge IN [has_attribute, has_value]
            WHERE edge.branch = $branch AND edge.status = "active" AND edge.to IS NULL)
            AND value.value <> "NULL"
        MATCH (device)-[has_name:HAS_ATTRIBUTE]->(:Attribute {name: "name"})-[name_value:HAS_VALUE]->(name:AttributeValue)
        WHERE all(edge IN [has_name, name_value] WHERE edge.status = "active" AND edge.to IS NULL)
        RETURN DISTINCT name.value AS name, value:AttributeValueIndexed AS is_indexed
        """,
        params={"attribute_name": attribute_name, "branch": registry.default_branch},
        name="test_devices_with_an_indexed_value",
    )
    return {str(result.get("name")): bool(result.get("is_indexed")) for result in results}


class TestMergeFinalCheckAndNodeSets(TestInfrahubApp):
    """What a merge validates after its last step, and the nodes that each of its migrations reaches.

    Each scenario creates a branch of its own from the default branch as the scenarios before it left it, and the
    scenarios run in the order written: the version of a schema change counts the schema changes stored before it.
    """

    @pytest.fixture(scope="class")
    async def default_branch_dataset(
        self, db: InfrahubDatabase, initialize_registry: None, client: InfrahubClient
    ) -> DefaultBranchDataset:
        _store_the_tag_kind_as_an_older_release_does()
        await store_default_branch_schema(db=db)
        await load_kinds(client, DEVICE, MODULE, CABLE, SCRATCH, SITE, branch_name=registry.default_branch)

        device_id = await create_node(client, DEVICE_KIND, name="d1", model="9300", serial="SN-1")
        cable_id = await create_node(client, CABLE_KIND, name="c1", color="red")
        await create_node(client, SCRATCH_KIND, name="s1")
        await create_node(client, SITE_KIND, name="p1")
        return DefaultBranchDataset(device_id=device_id, cable_id=cable_id)

    async def test_unique_attribute_that_the_branch_added_with_a_default_value_fails_the_merge_on_the_devices_of_the_default_branch(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        service: InfrahubServices,
        default_branch_dataset: DefaultBranchDataset,
    ) -> None:
        asset_tag: dict[str, Any] = {"name": "asset_tag", "default_value": "unassigned", **TEXT}
        branch = await client.branch.create(branch_name="asset-tag-unique")
        await load_kinds(client, kind_with("Device", asset_tag), branch_name=branch.name)
        await load_kinds(client, kind_with("Device", {**asset_tag, "unique": True}), branch_name=branch.name)
        for name, serial in (("d2", "SN-2"), ("d3", "SN-3")):
            await create_node(client, DEVICE_KIND, name=name, serial=serial)
        devices_before = await attribute_values(db, DEVICE_KIND)

        messages = await merge_refusal(client, branch.name)

        error = (
            "Failed to merge branch 'asset-tag-unique': the final check failed. The validation "
            "node.uniqueness_constraints.update of the kind 'TestingDevice' failed for 3 nodes. The merge was rolled "
            "back and the default branch is unchanged. Fix the cause and merge again."
        )
        assert messages == [error]
        assert await read_merge_application(client=client, db=db, source_branch=branch.name) == MergeApplication(
            status="ROLLED_BACK",
            steps=[
                MergeStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="ROLLED_BACK",
                    schema_change="asset-tag-unique:00002_testingdevice_asset_tag_add",
                    operations=["ELEMENT_ADD TestingDevice.asset_tag"],
                    # The two devices that the default branch created after the branch was created.
                    migrations=[
                        MergeMigration(
                            name="node.attribute.add",
                            path="schema/TestingDevice/asset_tag",
                            nbr_nodes=2,
                            status="ROLLED_BACK",
                        )
                    ],
                ),
                MergeStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="ROLLED_BACK",
                    schema_change="asset-tag-unique:00003_testingdevice_asset_tag_update",
                    operations=["ELEMENT_PROPERTY TestingDevice.asset_tag.unique"],
                    migrations=[
                        MergeMigration(
                            name="attribute.unique.update",
                            path="schema/TestingDevice/asset_tag/unique",
                            nbr_nodes=0,
                            status="ROLLED_BACK",
                        ),
                        MergeMigration(
                            name="node.uniqueness_constraints.update",
                            path="schema/TestingDevice/uniqueness_constraints",
                            nbr_nodes=0,
                            status="ROLLED_BACK",
                        ),
                    ],
                ),
            ],
            # The device from before the branch holds the default value from the branch, as the two others now do.
            final_validations=[
                MergeValidation(constraint_name="node.attribute.add", path="schema/TestingDevice/asset_tag"),
                MergeValidation(
                    constraint_name="node.uniqueness_constraints.update",
                    path="schema/TestingDevice/uniqueness_constraints",
                    result="FAILED",
                    nbr_failing_nodes=3,
                ),
            ],
            error=error,
        )
        assert attribute_names(DEVICE_KIND) == ["comment", "model", "name", "serial"]
        assert await stored_attribute_names(db, DEVICE_KIND) == ["comment", "model", "name", "serial"]
        assert await attribute_values(db, DEVICE_KIND) == devices_before
        assert await stored_branch_status(db, branch.name) == BranchStatus.OPEN
        assert await MergeWriteBlocker(cache=service.cache).get() is None
        await verify_graph(db=db, kinds=[DEVICE_KIND, *INTERNAL_SCHEMA_NODE_KINDS])

    async def test_value_longer_than_a_limit_that_a_later_schema_change_of_the_branch_raised_does_not_stop_the_merge(
        self, db: InfrahubDatabase, client: InfrahubClient, default_branch_dataset: DefaultBranchDataset
    ) -> None:
        branch = await client.branch.create(branch_name="comment-length")
        for max_length in (10, 50):
            await load_kinds(
                client,
                kind_with("Device", {"name": "comment", "parameters": {"max_length": max_length}, **TEXT}),
                branch_name=branch.name,
            )
        await create_node(client, DEVICE_KIND, name="d4", serial="SN-4", comment=THIRTY_CHARACTERS)

        await client.branch.merge(branch_name=branch.name)

        length_operations = [
            "ELEMENT_PROPERTY TestingDevice.comment.max_length",
            "ELEMENT_PROPERTY TestingDevice.comment.parameters.max_length",
        ]
        assert await read_merge_application(client=client, db=db, source_branch=branch.name) == MergeApplication(
            status="APPLIED",
            steps=[
                MergeStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="APPLIED",
                    schema_change="main:00002_testingdevice_comment_update_and_1_more",
                    operations=length_operations,
                ),
                MergeStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="APPLIED",
                    schema_change="main:00003_testingdevice_comment_update_and_1_more",
                    operations=length_operations,
                ),
            ],
            final_validations=[
                MergeValidation(
                    constraint_name="attribute.parameters.max_length.update",
                    path="schema/TestingDevice/comment/parameters.max_length",
                )
            ],
        )
        device = registry.schema.get(name=DEVICE_KIND, branch=registry.default_branch, duplicate=False)
        assert device.get_attribute(name="comment").parameters.max_length == 50
        assert (await attribute_values(db, DEVICE_KIND))["d4"]["comment"] == THIRTY_CHARACTERS
        assert await stored_branch_status(db, branch.name) == BranchStatus.MERGED
        await verify_graph(db=db, kinds=[DEVICE_KIND, *INTERNAL_SCHEMA_NODE_KINDS])

    async def test_value_that_a_node_of_each_branch_holds_for_an_attribute_made_unique_then_renamed_fails_the_merge(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        service: InfrahubServices,
        default_branch_dataset: DefaultBranchDataset,
    ) -> None:
        serial: dict[str, Any] = {"name": "serial", "unique": True, **TEXT}
        branch = await client.branch.create(branch_name="serial-unique-renamed")
        await load_kinds(client, kind_with("Device", serial), branch_name=branch.name)
        await load_kinds(
            client,
            with_renamed_attribute(
                kind_with("Device", serial), branch_name=branch.name, name="serial", new_name="serial_number"
            ),
            branch_name=branch.name,
        )
        await create_node(client, DEVICE_KIND, branch_name=branch.name, name="b1", serial_number="SN-9")
        await create_node(client, DEVICE_KIND, name="d5", serial="SN-9")
        devices_before = await attribute_values(db, DEVICE_KIND)

        messages = await merge_refusal(client, branch.name)

        error = (
            "Failed to merge branch 'serial-unique-renamed': the final check failed. The validation "
            "attribute.unique.update of the attribute 'serial_number' of 'TestingDevice' failed for 2 nodes. The "
            "validation node.uniqueness_constraints.update of the kind 'TestingDevice' failed for 2 nodes. The merge "
            "was rolled back and the default branch is unchanged. Fix the cause and merge again."
        )
        assert messages == [error]
        assert await read_merge_application(client=client, db=db, source_branch=branch.name) == MergeApplication(
            status="ROLLED_BACK",
            steps=[
                MergeStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="ROLLED_BACK",
                    schema_change="serial-unique-renamed:00004_testingdevice_serial_update",
                    operations=["ELEMENT_PROPERTY TestingDevice.serial.unique"],
                    migrations=[
                        MergeMigration(
                            name="attribute.unique.update",
                            path="schema/TestingDevice/serial/unique",
                            nbr_nodes=0,
                            status="ROLLED_BACK",
                        ),
                        MergeMigration(
                            name="node.uniqueness_constraints.update",
                            path="schema/TestingDevice/uniqueness_constraints",
                            nbr_nodes=0,
                            status="ROLLED_BACK",
                        ),
                    ],
                ),
                MergeStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="ROLLED_BACK",
                    schema_change="serial-unique-renamed:00005_testingdevice_serial_update",
                    operations=["ELEMENT_PROPERTY TestingDevice.serial.name"],
                    migrations=[
                        # The device that the default branch created after the branch was created.
                        MergeMigration(
                            name="attribute.name.update",
                            path="schema/TestingDevice/serial_number/name",
                            nbr_nodes=1,
                            status="ROLLED_BACK",
                        ),
                        MergeMigration(
                            name="node.uniqueness_constraints.update",
                            path="schema/TestingDevice/uniqueness_constraints",
                            nbr_nodes=0,
                            status="ROLLED_BACK",
                        ),
                    ],
                ),
            ],
            final_validations=[
                MergeValidation(
                    constraint_name="attribute.name.update", path="schema/TestingDevice/serial_number/name"
                ),
                MergeValidation(
                    constraint_name="attribute.unique.update",
                    path="schema/TestingDevice/serial_number/unique",
                    result="FAILED",
                    nbr_failing_nodes=2,
                ),
                MergeValidation(
                    constraint_name="node.uniqueness_constraints.update",
                    path="schema/TestingDevice/uniqueness_constraints",
                    result="FAILED",
                    nbr_failing_nodes=2,
                ),
            ],
            error=error,
        )
        assert attribute_names(DEVICE_KIND) == ["comment", "model", "name", "serial"]
        assert await stored_attribute_names(db, DEVICE_KIND) == ["comment", "model", "name", "serial"]
        assert await attribute_values(db, DEVICE_KIND) == devices_before
        assert await stored_branch_status(db, branch.name) == BranchStatus.OPEN
        assert await MergeWriteBlocker(cache=service.cache).get() is None
        await verify_graph(db=db, kinds=[DEVICE_KIND, *INTERNAL_SCHEMA_NODE_KINDS])

    async def test_unique_default_value_that_the_default_branch_added_fails_the_merge_on_the_nodes_that_the_branch_created(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        service: InfrahubServices,
        default_branch_dataset: DefaultBranchDataset,
    ) -> None:
        asset_tag: dict[str, Any] = {"name": "asset_tag", "default_value": "unassigned", **TEXT}
        branch = await client.branch.create(branch_name="modules-created")
        for name in ("m1", "m2"):
            await create_node(client, MODULE_KIND, branch_name=branch.name, name=name)
        await load_kinds(client, kind_with("Module", asset_tag), branch_name=registry.default_branch)
        await load_kinds(
            client, kind_with("Module", {**asset_tag, "unique": True}), branch_name=registry.default_branch
        )

        messages = await merge_refusal(client, branch.name)

        error = (
            "Failed to merge branch 'modules-created': the final check failed. The validation "
            "node.uniqueness_constraints.update of the kind 'TestingModule' failed for 2 nodes. The merge was rolled "
            "back and the default branch is unchanged. Fix the cause and merge again."
        )
        assert messages == [error]
        assert await read_merge_application(client=client, db=db, source_branch=branch.name) == MergeApplication(
            status="ROLLED_BACK",
            steps=[
                MergeStep(
                    direction="DEFAULT_ON_BRANCH",
                    status="ROLLED_BACK",
                    schema_change="main:00004_testingmodule_asset_tag_add",
                    operations=["ELEMENT_ADD TestingModule.asset_tag"],
                    # The two modules that the branch created.
                    migrations=[
                        MergeMigration(
                            name="node.attribute.add",
                            path="schema/TestingModule/asset_tag",
                            nbr_nodes=2,
                            status="ROLLED_BACK",
                        )
                    ],
                ),
                MergeStep(
                    direction="DEFAULT_ON_BRANCH",
                    status="ROLLED_BACK",
                    schema_change="main:00005_testingmodule_asset_tag_update",
                    operations=["ELEMENT_PROPERTY TestingModule.asset_tag.unique"],
                    migrations=[
                        MergeMigration(
                            name="attribute.unique.update",
                            path="schema/TestingModule/asset_tag/unique",
                            nbr_nodes=0,
                            status="ROLLED_BACK",
                        ),
                        MergeMigration(
                            name="node.uniqueness_constraints.update",
                            path="schema/TestingModule/uniqueness_constraints",
                            nbr_nodes=0,
                            status="ROLLED_BACK",
                        ),
                    ],
                ),
            ],
            final_validations=[
                MergeValidation(constraint_name="node.attribute.add", path="schema/TestingModule/asset_tag"),
                MergeValidation(
                    constraint_name="node.uniqueness_constraints.update",
                    path="schema/TestingModule/uniqueness_constraints",
                    result="FAILED",
                    nbr_failing_nodes=2,
                ),
            ],
            error=error,
        )
        assert attribute_names(MODULE_KIND) == ["asset_tag", "name"]
        assert await attribute_values(db, MODULE_KIND) == {}
        assert await stored_branch_status(db, branch.name) == BranchStatus.OPEN
        assert await MergeWriteBlocker(cache=service.cache).get() is None
        await verify_graph(db=db, kinds=[MODULE_KIND, *INTERNAL_SCHEMA_NODE_KINDS])

    async def test_schema_changes_of_the_default_branch_reach_the_devices_that_the_branch_created_and_the_attribute_that_it_renamed(
        self, db: InfrahubDatabase, client: InfrahubClient, default_branch_dataset: DefaultBranchDataset
    ) -> None:
        model: dict[str, Any] = {"name": "model", **TEXT}
        branch = await client.branch.create(branch_name="model-renamed")
        await load_kinds(
            client,
            with_renamed_attribute(
                kind_with("Device", model), branch_name=branch.name, name="model", new_name="hardware_model"
            ),
            branch_name=branch.name,
        )
        for name, hardware_model in (("b2", "100"), ("b3", "200"), ("b4", "300")):
            await create_node(client, DEVICE_KIND, branch_name=branch.name, name=name, hardware_model=hardware_model)
        await load_kinds(
            client,
            kind_with("Device", {"name": "location", "default_value": "unknown", **TEXT}),
            branch_name=registry.default_branch,
        )
        await load_kinds(
            client, kind_with("Device", {**model, "kind": "TextArea"}), branch_name=registry.default_branch
        )

        await client.branch.merge(branch_name=branch.name)

        assert await read_merge_application(client=client, db=db, source_branch=branch.name) == MergeApplication(
            status="APPLIED",
            steps=[
                MergeStep(
                    direction="DEFAULT_ON_BRANCH",
                    status="APPLIED",
                    schema_change="main:00006_testingdevice_location_add",
                    operations=["ELEMENT_ADD TestingDevice.location"],
                    # The three devices that the branch created.
                    migrations=[
                        MergeMigration(name="node.attribute.add", path="schema/TestingDevice/location", nbr_nodes=3)
                    ],
                ),
                MergeStep(
                    direction="DEFAULT_ON_BRANCH",
                    status="APPLIED",
                    schema_change="main:00007_testingdevice_model_update",
                    operations=["ELEMENT_PROPERTY TestingDevice.model.kind"],
                    # This migration reports no number of nodes; the stored values below show the four that it changed.
                    migrations=[
                        MergeMigration(
                            name="attribute.kind.update", path="schema/TestingDevice/hardware_model/kind", nbr_nodes=0
                        )
                    ],
                ),
                MergeStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="APPLIED",
                    schema_change="main:00008_testingdevice_model_update",
                    operations=["ELEMENT_PROPERTY TestingDevice.model.name"],
                    # The default branch created no device after the branch was created.
                    migrations=[
                        MergeMigration(
                            name="attribute.name.update", path="schema/TestingDevice/hardware_model/name", nbr_nodes=0
                        )
                    ],
                ),
            ],
            final_validations=[
                MergeValidation(
                    constraint_name="attribute.kind.update", path="schema/TestingDevice/hardware_model/kind"
                ),
                MergeValidation(
                    constraint_name="attribute.name.update", path="schema/TestingDevice/hardware_model/name"
                ),
                MergeValidation(constraint_name="node.attribute.add", path="schema/TestingDevice/location"),
            ],
        )
        device = registry.schema.get(name=DEVICE_KIND, branch=registry.default_branch, duplicate=False)
        assert device.get_attribute(name="hardware_model").kind == "TextArea"
        assert await _devices_with_an_indexed_value(db, "hardware_model") == {
            "d1": False,
            "b2": False,
            "b3": False,
            "b4": False,
        }
        assert {
            name: (values["hardware_model"], values["location"])
            for name, values in (await attribute_values(db, DEVICE_KIND)).items()
        } == {
            "d1": ("9300", "unknown"),
            "d2": (None, "unknown"),
            "d3": (None, "unknown"),
            "d4": (None, "unknown"),
            "d5": (None, "unknown"),
            "b2": ("100", "unknown"),
            "b3": ("200", "unknown"),
            "b4": ("300", "unknown"),
        }
        assert await stored_branch_status(db, branch.name) == BranchStatus.MERGED
        await verify_graph(db=db, kinds=[DEVICE_KIND, *INTERNAL_SCHEMA_NODE_KINDS])

    async def test_attributes_that_the_branch_added_reach_every_node_whatever_the_branch_support_of_their_data(
        self, db: InfrahubDatabase, client: InfrahubClient, default_branch_dataset: DefaultBranchDataset
    ) -> None:
        branch = await client.branch.create(branch_name="every-branch-support")
        await load_kinds(
            client,
            {**kind_with("Scratch", {"name": "note", "default_value": "n/a", **TEXT}), "branch": "local"},
            kind_with("Device", {"name": "draft", "default_value": "n/a", "branch": "local", **TEXT}),
            {**kind_with("Site", {"name": "region", "default_value": "emea", **TEXT}), "branch": "agnostic"},
            branch_name=branch.name,
        )
        await create_node(client, SITE_KIND, branch_name=branch.name, name="p3")
        await create_node(client, SCRATCH_KIND, name="s2")
        await create_node(client, DEVICE_KIND, name="d6", serial="SN-6")
        await create_node(client, SITE_KIND, name="p2")
        await load_kinds(
            client,
            {**kind_with("Site", {"name": "timezone", "default_value": "utc", **TEXT}), "branch": "agnostic"},
            branch_name=registry.default_branch,
        )

        await client.branch.merge(branch_name=branch.name)

        assert await read_merge_application(client=client, db=db, source_branch=branch.name) == MergeApplication(
            status="APPLIED",
            steps=[
                MergeStep(
                    direction="DEFAULT_ON_BRANCH",
                    status="APPLIED",
                    schema_change="main:00009_testingsite_timezone_add",
                    operations=["ELEMENT_ADD TestingSite.timezone"],
                    # The load on the default branch reached the site that the branch created, which every branch reads.
                    migrations=[
                        MergeMigration(name="node.attribute.add", path="schema/TestingSite/timezone", nbr_nodes=0)
                    ],
                ),
                MergeStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="APPLIED",
                    schema_change="main:00010_testingdevice_draft_add_and_2_more",
                    operations=[
                        "ELEMENT_ADD TestingDevice.draft",
                        "ELEMENT_ADD TestingScratch.note",
                        "ELEMENT_ADD TestingSite.region",
                    ],
                    migrations=[
                        # Every device of the default branch: no merge copies data that only its branch holds.
                        MergeMigration(name="node.attribute.add", path="schema/TestingDevice/draft", nbr_nodes=9),
                        # Both nodes of the kind that only its branch holds.
                        MergeMigration(name="node.attribute.add", path="schema/TestingScratch/note", nbr_nodes=2),
                        # The site that the default branch created after the branch was created.
                        MergeMigration(name="node.attribute.add", path="schema/TestingSite/region", nbr_nodes=1),
                    ],
                ),
            ],
            final_validations=[
                MergeValidation(constraint_name="node.attribute.add", path="schema/TestingDevice/draft"),
                MergeValidation(constraint_name="node.attribute.add", path="schema/TestingScratch/note"),
                MergeValidation(constraint_name="node.attribute.add", path="schema/TestingSite/region"),
                MergeValidation(constraint_name="node.attribute.add", path="schema/TestingSite/timezone"),
            ],
        )
        assert await attribute_values(db, SCRATCH_KIND) == {"s1": {"note": "n/a"}, "s2": {"note": "n/a"}}
        assert {
            name: values["draft"] for name, values in (await attribute_values(db, DEVICE_KIND)).items()
        } == dict.fromkeys(("d1", "d2", "d3", "d4", "d5", "d6", "b2", "b3", "b4"), "n/a")
        assert await attribute_values(db, SITE_KIND) == {
            "p1": {"region": "emea", "timezone": "utc"},
            "p2": {"region": "emea", "timezone": "utc"},
            "p3": {"region": "emea", "timezone": "utc"},
        }
        assert await stored_branch_status(db, branch.name) == BranchStatus.MERGED
        await verify_graph(db=db, kinds=[SCRATCH_KIND, DEVICE_KIND, SITE_KIND, *INTERNAL_SCHEMA_NODE_KINDS])

    async def test_attribute_that_the_default_branch_removed_leaves_the_nodes_of_a_kind_that_the_branch_renamed(
        self, db: InfrahubDatabase, client: InfrahubClient, default_branch_dataset: DefaultBranchDataset
    ) -> None:
        branch = await client.branch.create(branch_name="cable-renamed")
        cable_schema_id = registry.schema.get(name=CABLE_KIND, branch=branch.name, duplicate=False).id
        await load_kinds(client, {**kind_with("Link"), "id": cable_schema_id}, branch_name=branch.name)
        await create_node(client, LINK_KIND, branch_name=branch.name, name="c2", color="blue")
        await load_kinds(
            client,
            kind_with("Cable", {"name": "color", "state": "absent", **TEXT}),
            branch_name=registry.default_branch,
        )
        await create_node(client, CABLE_KIND, name="c3")

        await client.branch.merge(branch_name=branch.name)

        assert await read_merge_application(client=client, db=db, source_branch=branch.name) == MergeApplication(
            status="APPLIED",
            steps=[
                MergeStep(
                    direction="DEFAULT_ON_BRANCH",
                    status="APPLIED",
                    schema_change="main:00011_testingcable_color_remove",
                    operations=["ELEMENT_REMOVE TestingCable.color"],
                    # The cable from before the branch, whose kind the branch changed, and the one that the branch created.
                    migrations=[
                        MergeMigration(name="node.attribute.remove", path="schema/TestingLink/color", nbr_nodes=2)
                    ],
                ),
                MergeStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="APPLIED",
                    schema_change="main:00012_testingcable_rename",
                    operations=["NODE_RENAME TestingCable"],
                    # The cable that the default branch created after the branch was created.
                    migrations=[MergeMigration(name="node.name.update", path="schema/TestingLink/name", nbr_nodes=1)],
                ),
            ],
            final_validations=[
                MergeValidation(constraint_name="node.attribute.remove", path="schema/TestingLink/color"),
                MergeValidation(constraint_name="node.name.update", path="schema/TestingLink/name"),
            ],
        )
        default_branch_schema = registry.schema.get_schema_branch(name=registry.default_branch)
        assert (default_branch_schema.has(name=CABLE_KIND), default_branch_schema.has(name=LINK_KIND)) == (False, True)
        assert attribute_names(LINK_KIND) == ["name"]
        assert await stored_attribute_names(db, LINK_KIND) == ["name"]
        assert await attribute_values(db, LINK_KIND) == {"c1": {}, "c2": {}, "c3": {}}
        cable = await NodeManager.get_one(db=db, id=default_branch_dataset.cable_id, branch=registry.default_branch)
        assert cable is not None
        assert cable.get_kind() == LINK_KIND
        assert await stored_branch_status(db, branch.name) == BranchStatus.MERGED
        await verify_graph(db=db, kinds=[LINK_KIND, *INTERNAL_SCHEMA_NODE_KINDS])

    async def test_core_schema_update_of_the_default_branch_with_a_property_that_no_schema_load_can_change_is_applied(
        self, db: InfrahubDatabase, client: InfrahubClient, default_branch_dataset: DefaultBranchDataset
    ) -> None:
        branch = await client.branch.create(branch_name="open-during-the-core-schema-update")
        await create_node(client, MODULE_KIND, branch_name=branch.name, name="m3", asset_tag="M-3")
        await update_core_schema(db=db, candidate_builder=build_schema_candidate_builder(), initialize=False)

        await client.branch.merge(branch_name=branch.name)

        assert await read_merge_application(client=client, db=db, source_branch=branch.name) == MergeApplication(
            status="APPLIED",
            steps=[
                MergeStep(
                    direction="DEFAULT_ON_BRANCH",
                    status="APPLIED",
                    schema_change="main:00013_builtintag_branch_update",
                    operations=["NODE_PROPERTY BuiltinTag.branch"],
                )
            ],
        )
        tag = registry.schema.get(name=TAG_KIND, branch=registry.default_branch, duplicate=False)
        assert tag.branch == BranchSupportType.AWARE
        assert await attribute_values(db, MODULE_KIND) == {"m3": {"asset_tag": "M-3"}}
        assert await stored_branch_status(db, branch.name) == BranchStatus.MERGED
        await verify_graph(db=db, kinds=[MODULE_KIND, TAG_KIND, *INTERNAL_SCHEMA_NODE_KINDS])
