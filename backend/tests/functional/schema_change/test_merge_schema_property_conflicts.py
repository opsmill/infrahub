from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest
from infrahub_sdk.protocols import CoreProposedChange as SdkCoreProposedChange

from infrahub.core.branch.enums import BranchStatus
from infrahub.core.manager import NodeManager
from infrahub.core.protocols import CoreDataCheck, CoreProposedChange
from infrahub.core.registry import registry
from infrahub.core.schema.constants import INTERNAL_SCHEMA_NODE_KINDS
from infrahub.database.validation import verify_graph
from infrahub.proposed_change.constants import ProposedChangeState
from tests.helpers.constants import PREFECT_EVENT_WAIT_SECONDS
from tests.helpers.schema_load import store_default_branch_schema
from tests.helpers.test_app import TestInfrahubApp

from .shared import (
    MergeApplication,
    MergeStep,
    MergeValidation,
    create_node,
    kind_with,
    load_kinds,
    read_merge_application,
    stored_branch_status,
    with_attribute_property,
)

if TYPE_CHECKING:
    from infrahub_sdk import InfrahubClient

    from infrahub.core.schema import AttributeSchema
    from infrahub.database import InfrahubDatabase

DEVICE_KIND = "TestingDevice"
BRANCH_NAME = "device-properties"
DATA_INTEGRITY_LABEL = "Data Integrity"

RESOLVE_CONFLICT_MUTATION = """
mutation ($id: String!, $selected_branch: ConflictSelection!) {
  ResolveDiffConflict(data: {conflict_id: $id, selected_branch: $selected_branch}) { ok }
}
"""

DEVICE_STATUSES_AND_ROLES_QUERY = """
query {
  TestingDevice { edges { node { name { value } status { value } role { value } } } }
}
"""

DEVICE = kind_with(
    "Device",
    {"name": "name", "kind": "Text", "unique": True},
    {"name": "model", "kind": "Text", "optional": True},
    {"name": "serial", "kind": "Text", "optional": True},
    {
        "name": "status",
        "kind": "Dropdown",
        "optional": True,
        "choices": [{"name": "active", "label": "Active"}, {"name": "maintenance", "label": "Maintenance"}],
    },
    {"name": "role", "kind": "Text", "optional": True, "enum": ["leaf", "spine"]},
)


@dataclass(frozen=True)
class SchemaPropertyConflict:
    """One conflict of the diff of a proposed change, as its Data Integrity check stores it."""

    kind: str
    values: dict[str, str]
    """The value that each branch gives the property, by the name of the branch, as the diff stores it."""

    conflict_id: str


async def _open_proposed_change(client: InfrahubClient, branch_name: str) -> SdkCoreProposedChange:
    proposed_change = await client.create(
        kind=SdkCoreProposedChange,
        data={"source_branch": branch_name, "destination_branch": registry.default_branch, "name": branch_name},
    )
    await proposed_change.save()
    return proposed_change


async def _conflicts(db: InfrahubDatabase, proposed_change_id: str) -> dict[str, SchemaPropertyConflict]:
    """Return the conflicts on device attributes of a proposed change once its Data Integrity validator completed.

    Each conflict is keyed as `<attribute>.<property>`.

    Raises:
        AssertionError: When the validator does not complete within the wait window.

    """
    device = registry.schema.get(name=DEVICE_KIND, branch=registry.default_branch, duplicate=False)
    attribute_names_by_id = {attribute.id: attribute.name for attribute in device.attributes}
    for _ in range(PREFECT_EVENT_WAIT_SECONDS):
        proposed_change = await NodeManager.get_one(
            db=db, id=proposed_change_id, kind=CoreProposedChange, raise_on_error=True
        )
        for validator in (await proposed_change.validations.get_peers(db=db)).values():
            if validator.label.value != DATA_INTEGRITY_LABEL or validator.state.value.value != "completed":
                continue
            checks = await validator.checks.get_peers(db=db, peer_type=CoreDataCheck)
            return {
                f"{attribute_names_by_id[conflict['id']]}.{conflict['name']}": SchemaPropertyConflict(
                    kind=conflict["kind"],
                    values={change["branch"]: change["new"] for change in conflict["changes"]},
                    conflict_id=check.enriched_conflict_id.value,
                )
                for check in checks.values()
                for conflict in check.conflicts.value
            }
        await asyncio.sleep(1)
    raise AssertionError(f"The Data Integrity validator of the proposed change {proposed_change_id} did not complete")


async def _select_branch(client: InfrahubClient, conflict: SchemaPropertyConflict, selected_branch: str) -> None:
    result = await client.execute_graphql(
        query=RESOLVE_CONFLICT_MUTATION, variables={"id": conflict.conflict_id, "selected_branch": selected_branch}
    )
    assert result["ResolveDiffConflict"]["ok"] is True


async def _merge(proposed_change: SdkCoreProposedChange) -> None:
    proposed_change.state.value = ProposedChangeState.MERGED.value
    await proposed_change.save()


def _device_attribute(name: str) -> AttributeSchema:
    device = registry.schema.get(name=DEVICE_KIND, branch=registry.default_branch, duplicate=False)
    return device.get_attribute(name=name)


async def _stored_device_attribute(db: InfrahubDatabase, name: str) -> AttributeSchema:
    """Return an attribute of the device kind as the database stores it for the default branch."""
    default_branch = registry.get_branch_from_registry(branch=registry.default_branch)
    stored_schema = await registry.schema.load_schema_from_db(db=db, branch=default_branch)
    return stored_schema.get(name=DEVICE_KIND, duplicate=False).get_attribute(name=name)


class TestMergeOfSchemaPropertiesThatBothBranchesChanged(TestInfrahubApp):
    """Merge, through a proposed change, of a branch that changed four properties that the default branch also changed."""

    @pytest.fixture(scope="class")
    async def default_branch_dataset(
        self, db: InfrahubDatabase, initialize_registry: None, client: InfrahubClient
    ) -> None:
        await store_default_branch_schema(db=db)
        await load_kinds(client, DEVICE, branch_name=registry.default_branch)
        await create_node(
            client, DEVICE_KIND, name="leaf-1", model="QFX5120", serial="S1", status="active", role="leaf"
        )

    async def test_each_property_that_both_branches_changed_holds_the_value_of_the_branch_that_the_reviewer_selects(
        self, db: InfrahubDatabase, client: InfrahubClient, default_branch_dataset: None
    ) -> None:
        choices = [{"name": "active", "label": "Active"}, {"name": "maintenance", "label": "Maintenance"}]
        branch = await client.branch.create(branch_name=BRANCH_NAME)
        # One property per load, so that each step of the merge is either applied or skipped as a whole.
        branch_device = with_attribute_property(DEVICE, "model", label="Hardware model")
        await load_kinds(client, branch_device, branch_name=branch.name)
        branch_device = with_attribute_property(branch_device, "serial", label="Serial no.")
        await load_kinds(client, branch_device, branch_name=branch.name)
        branch_device = with_attribute_property(
            branch_device, "status", choices=[*choices, {"name": "planned", "label": "Planned"}]
        )
        await load_kinds(client, branch_device, branch_name=branch.name)
        await create_node(client, DEVICE_KIND, branch_name=branch.name, name="leaf-2", status="planned")
        branch_device = with_attribute_property(branch_device, "role", enum=["leaf", "spine", "core"])
        await load_kinds(client, branch_device, branch_name=branch.name)

        default_device = with_attribute_property(DEVICE, "model", label="Device model")
        await load_kinds(client, default_device, branch_name=registry.default_branch)
        default_device = with_attribute_property(default_device, "serial", label="Serial number")
        await load_kinds(client, default_device, branch_name=registry.default_branch)
        default_device = with_attribute_property(
            default_device, "status", choices=[*choices, {"name": "retired", "label": "Retired"}]
        )
        await load_kinds(client, default_device, branch_name=registry.default_branch)
        default_device = with_attribute_property(default_device, "role", enum=["leaf", "spine", "edge"])
        await load_kinds(client, default_device, branch_name=registry.default_branch)
        proposed_change = await _open_proposed_change(client, branch.name)

        conflicts = await _conflicts(db, proposed_change.id)
        assert sorted(conflicts) == ["model.label", "role.enum", "serial.label", "status.choices"]
        assert {conflict.kind for conflict in conflicts.values()} == {"SchemaAttribute"}
        assert conflicts["model.label"].values == {"main": "Device model", BRANCH_NAME: "Hardware model"}
        assert conflicts["serial.label"].values == {"main": "Serial number", BRANCH_NAME: "Serial no."}
        assert {
            branch_name: sorted(choice["name"] for choice in json.loads(value))
            for branch_name, value in conflicts["status.choices"].values.items()
        } == {"main": ["active", "maintenance", "retired"], BRANCH_NAME: ["active", "maintenance", "planned"]}
        assert {branch_name: json.loads(value) for branch_name, value in conflicts["role.enum"].values.items()} == {
            "main": ["leaf", "spine", "edge"],
            BRANCH_NAME: ["leaf", "spine", "core"],
        }
        await _select_branch(client, conflicts["model.label"], "DIFF_BRANCH")
        await _select_branch(client, conflicts["serial.label"], "BASE_BRANCH")
        await _select_branch(client, conflicts["status.choices"], "DIFF_BRANCH")
        await _select_branch(client, conflicts["role.enum"], "BASE_BRANCH")
        await _merge(proposed_change)

        assert await read_merge_application(client=client, db=db, source_branch=branch.name) == MergeApplication(
            status="APPLIED",
            steps=[
                MergeStep(
                    direction="DEFAULT_ON_BRANCH",
                    status="SKIPPED",
                    schema_change="main:00002_testingdevice_model_update",
                    left_out=[("ELEMENT_PROPERTY TestingDevice.model.label", "CONFLICT_RESOLVED_FOR_BRANCH")],
                ),
                MergeStep(
                    direction="DEFAULT_ON_BRANCH",
                    status="APPLIED",
                    schema_change="main:00003_testingdevice_serial_update",
                    operations=["ELEMENT_PROPERTY TestingDevice.serial.label"],
                ),
                MergeStep(
                    direction="DEFAULT_ON_BRANCH",
                    status="SKIPPED",
                    schema_change="main:00004_testingdevice_status_update",
                    left_out=[("ELEMENT_PROPERTY TestingDevice.status.choices", "CONFLICT_RESOLVED_FOR_BRANCH")],
                ),
                MergeStep(
                    direction="DEFAULT_ON_BRANCH",
                    status="APPLIED",
                    schema_change="main:00005_testingdevice_role_update",
                    operations=["ELEMENT_PROPERTY TestingDevice.role.enum"],
                ),
                MergeStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="APPLIED",
                    schema_change="main:00006_testingdevice_model_update",
                    operations=["ELEMENT_PROPERTY TestingDevice.model.label"],
                ),
                MergeStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="SKIPPED",
                    schema_change=f"{BRANCH_NAME}:00003_testingdevice_serial_update",
                    left_out=[("ELEMENT_PROPERTY TestingDevice.serial.label", "CONFLICT_RESOLVED_FOR_DEFAULT_BRANCH")],
                ),
                MergeStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="APPLIED",
                    schema_change="main:00007_testingdevice_status_update",
                    operations=["ELEMENT_PROPERTY TestingDevice.status.choices"],
                ),
                MergeStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="SKIPPED",
                    schema_change=f"{BRANCH_NAME}:00005_testingdevice_role_update",
                    left_out=[("ELEMENT_PROPERTY TestingDevice.role.enum", "CONFLICT_RESOLVED_FOR_DEFAULT_BRANCH")],
                ),
            ],
            final_validations=[
                MergeValidation(constraint_name="attribute.choices.update", path="schema/TestingDevice/status/choices"),
                MergeValidation(constraint_name="attribute.enum.update", path="schema/TestingDevice/role/enum"),
            ],
        )
        expected_choices = ["active", "maintenance", "planned"]
        assert _device_attribute("model").label == "Hardware model"
        assert _device_attribute("serial").label == "Serial number"
        assert sorted(choice.name for choice in _device_attribute("status").choices or []) == expected_choices
        assert _device_attribute("role").enum == ["leaf", "spine", "edge"]
        assert (await _stored_device_attribute(db, "model")).label == "Hardware model"
        assert (await _stored_device_attribute(db, "serial")).label == "Serial number"
        stored_status = await _stored_device_attribute(db, "status")
        assert sorted(choice.name for choice in stored_status.choices or []) == expected_choices
        assert (await _stored_device_attribute(db, "role")).enum == ["leaf", "spine", "edge"]
        devices = await client.execute_graphql(query=DEVICE_STATUSES_AND_ROLES_QUERY)
        assert {
            edge["node"]["name"]["value"]: (edge["node"]["status"]["value"], edge["node"]["role"]["value"])
            for edge in devices[DEVICE_KIND]["edges"]
        } == {"leaf-1": ("active", "leaf"), "leaf-2": ("planned", None)}
        assert await stored_branch_status(db, branch.name) == BranchStatus.MERGED
        await verify_graph(db=db, kinds=[DEVICE_KIND, *INTERNAL_SCHEMA_NODE_KINDS])
