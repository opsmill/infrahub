from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.branch.enums import BranchStatus
from infrahub.core.merge.write_blocker import MergeWriteBlocker
from infrahub.core.registry import registry
from infrahub.core.schema.constants import INTERNAL_SCHEMA_NODE_KINDS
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
)

if TYPE_CHECKING:
    from infrahub_sdk import InfrahubClient

    from infrahub.database import InfrahubDatabase
    from infrahub.services import InfrahubServices

DEVICE_KIND = "TestingDevice"
NAME: dict[str, Any] = {"name": "name", "kind": "Text", "unique": True}
TEXT: dict[str, Any] = {"kind": "Text", "optional": True}

DEVICE = kind_with("Device", NAME, {"name": "model", **TEXT}, {"name": "serial", **TEXT}, {"name": "comment", **TEXT})


class TestMergeFinalCheck(TestInfrahubApp):
    """What a merge validates after its last step."""

    @pytest.fixture(scope="class")
    async def default_branch_with_a_device(
        self, db: InfrahubDatabase, initialize_registry: None, client: InfrahubClient
    ) -> None:
        await store_default_branch_schema(db=db)
        await load_kinds(client, DEVICE, branch_name=registry.default_branch)
        await create_node(client, DEVICE_KIND, name="d1", model="9300", serial="SN-1")

    async def test_unique_attribute_that_the_branch_added_with_a_default_value_fails_the_merge_on_the_devices_of_the_default_branch(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        service: InfrahubServices,
        default_branch_with_a_device: None,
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
            "node.uniqueness_constraints.update of the kind 'TestingDevice' failed for 3 objects. The merge was rolled "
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
