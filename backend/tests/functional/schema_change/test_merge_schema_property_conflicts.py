from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from operator import attrgetter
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
    attribute_values,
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
DATA_INTEGRITY_LABEL = "Data Integrity"

RESOLVE_CONFLICT_MUTATION = """
mutation ($id: String!, $selected_branch: ConflictSelection!) {
  ResolveDiffConflict(data: {conflict_id: $id, selected_branch: $selected_branch}) { ok }
}
"""

DEVICE_ROLES_QUERY = """
query {
  TestingDevice { edges { node { name { value } role { value } } } }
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
    property_name: str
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


async def _conflicts(db: InfrahubDatabase, proposed_change_id: str) -> list[SchemaPropertyConflict]:
    """Return the conflicts of a proposed change once its Data Integrity validator completed.

    Raises:
        AssertionError: When the validator does not complete within the wait window.

    """
    for _ in range(PREFECT_EVENT_WAIT_SECONDS):
        proposed_change = await NodeManager.get_one(
            db=db, id=proposed_change_id, kind=CoreProposedChange, raise_on_error=True
        )
        for validator in (await proposed_change.validations.get_peers(db=db)).values():
            if validator.label.value != DATA_INTEGRITY_LABEL or validator.state.value.value != "completed":
                continue
            checks = await validator.checks.get_peers(db=db, peer_type=CoreDataCheck)
            return sorted(
                (
                    SchemaPropertyConflict(
                        kind=conflict["kind"],
                        property_name=conflict["name"],
                        values={change["branch"]: change["new"] for change in conflict["changes"]},
                        conflict_id=check.enriched_conflict_id.value,
                    )
                    for check in checks.values()
                    for conflict in check.conflicts.value
                ),
                key=attrgetter("property_name"),
            )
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
    """Merges, through a proposed change, of a branch that changed a property that the default branch also changed.

    The scenarios run in the order written: the version of a schema change counts the schema changes stored before it.
    """

    @pytest.fixture(scope="class")
    async def default_branch_dataset(
        self, db: InfrahubDatabase, initialize_registry: None, client: InfrahubClient
    ) -> None:
        await store_default_branch_schema(db=db)
        await load_kinds(client, DEVICE, branch_name=registry.default_branch)
        await create_node(
            client, DEVICE_KIND, name="leaf-1", model="QFX5120", serial="S1", status="active", role="leaf"
        )

    async def test_label_that_both_branches_changed_takes_the_value_of_the_branch_when_the_reviewer_selects_the_branch(
        self, db: InfrahubDatabase, client: InfrahubClient, default_branch_dataset: None
    ) -> None:
        branch = await client.branch.create(branch_name="model-label")
        await load_kinds(
            client, with_attribute_property(DEVICE, "model", label="Hardware model"), branch_name=branch.name
        )
        await load_kinds(
            client, with_attribute_property(DEVICE, "model", label="Device model"), branch_name=registry.default_branch
        )
        proposed_change = await _open_proposed_change(client, branch.name)

        [conflict] = await _conflicts(db, proposed_change.id)
        assert (conflict.kind, conflict.property_name, conflict.values) == (
            "SchemaAttribute",
            "label",
            {"main": "Device model", "model-label": "Hardware model"},
        )
        await _select_branch(client, conflict, "DIFF_BRANCH")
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
                    direction="BRANCH_ON_DEFAULT",
                    status="APPLIED",
                    schema_change="main:00003_testingdevice_model_update",
                    operations=["ELEMENT_PROPERTY TestingDevice.model.label"],
                ),
            ],
        )
        assert _device_attribute("model").label == "Hardware model"
        assert (await _stored_device_attribute(db, "model")).label == "Hardware model"
        assert await stored_branch_status(db, branch.name) == BranchStatus.MERGED
        await verify_graph(db=db, kinds=[DEVICE_KIND, *INTERNAL_SCHEMA_NODE_KINDS])

    async def test_label_that_both_branches_changed_keeps_the_value_of_the_default_branch_when_the_reviewer_selects_it(
        self, db: InfrahubDatabase, client: InfrahubClient, default_branch_dataset: None
    ) -> None:
        branch = await client.branch.create(branch_name="serial-label")
        await load_kinds(client, with_attribute_property(DEVICE, "serial", label="Serial no."), branch_name=branch.name)
        await load_kinds(
            client,
            with_attribute_property(DEVICE, "serial", label="Serial number"),
            branch_name=registry.default_branch,
        )
        proposed_change = await _open_proposed_change(client, branch.name)

        [conflict] = await _conflicts(db, proposed_change.id)
        assert (conflict.kind, conflict.property_name, conflict.values) == (
            "SchemaAttribute",
            "label",
            {"main": "Serial number", "serial-label": "Serial no."},
        )
        await _select_branch(client, conflict, "BASE_BRANCH")
        await _merge(proposed_change)

        assert await read_merge_application(client=client, db=db, source_branch=branch.name) == MergeApplication(
            status="APPLIED",
            steps=[
                MergeStep(
                    direction="DEFAULT_ON_BRANCH",
                    status="APPLIED",
                    schema_change="main:00004_testingdevice_serial_update",
                    operations=["ELEMENT_PROPERTY TestingDevice.serial.label"],
                ),
                MergeStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="SKIPPED",
                    schema_change="serial-label:00004_testingdevice_serial_update",
                    left_out=[("ELEMENT_PROPERTY TestingDevice.serial.label", "CONFLICT_RESOLVED_FOR_DEFAULT_BRANCH")],
                ),
            ],
        )
        assert _device_attribute("serial").label == "Serial number"
        assert (await _stored_device_attribute(db, "serial")).label == "Serial number"
        assert await stored_branch_status(db, branch.name) == BranchStatus.MERGED
        await verify_graph(db=db, kinds=[DEVICE_KIND, *INTERNAL_SCHEMA_NODE_KINDS])

    async def test_dropdown_whose_choices_both_branches_changed_holds_the_list_of_the_branch_that_the_reviewer_selects(
        self, db: InfrahubDatabase, client: InfrahubClient, default_branch_dataset: None
    ) -> None:
        choices = [{"name": "active", "label": "Active"}, {"name": "maintenance", "label": "Maintenance"}]
        branch = await client.branch.create(branch_name="status-choices")
        await load_kinds(
            client,
            with_attribute_property(DEVICE, "status", choices=[*choices, {"name": "planned", "label": "Planned"}]),
            branch_name=branch.name,
        )
        await create_node(client, DEVICE_KIND, branch_name=branch.name, name="leaf-2", status="planned")
        await load_kinds(
            client,
            with_attribute_property(DEVICE, "status", choices=[*choices, {"name": "retired", "label": "Retired"}]),
            branch_name=registry.default_branch,
        )
        proposed_change = await _open_proposed_change(client, branch.name)

        [conflict] = await _conflicts(db, proposed_change.id)
        assert (conflict.kind, conflict.property_name) == ("SchemaAttribute", "choices")
        assert {
            branch_name: sorted(choice["name"] for choice in json.loads(value))
            for branch_name, value in conflict.values.items()
        } == {
            "main": ["active", "maintenance", "retired"],
            "status-choices": ["active", "maintenance", "planned"],
        }
        await _select_branch(client, conflict, "DIFF_BRANCH")
        await _merge(proposed_change)

        assert await read_merge_application(client=client, db=db, source_branch=branch.name) == MergeApplication(
            status="APPLIED",
            steps=[
                MergeStep(
                    direction="DEFAULT_ON_BRANCH",
                    status="SKIPPED",
                    schema_change="main:00005_testingdevice_status_update",
                    left_out=[("ELEMENT_PROPERTY TestingDevice.status.choices", "CONFLICT_RESOLVED_FOR_BRANCH")],
                ),
                MergeStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="APPLIED",
                    schema_change="main:00006_testingdevice_status_update",
                    operations=["ELEMENT_PROPERTY TestingDevice.status.choices"],
                ),
            ],
            final_validations=[
                MergeValidation(constraint_name="attribute.choices.update", path="schema/TestingDevice/status/choices")
            ],
        )
        expected_choices = ["active", "maintenance", "planned"]
        assert sorted(choice.name for choice in _device_attribute("status").choices or []) == expected_choices
        stored_status = await _stored_device_attribute(db, "status")
        assert sorted(choice.name for choice in stored_status.choices or []) == expected_choices
        assert {name: values["status"] for name, values in (await attribute_values(db, DEVICE_KIND)).items()} == {
            "leaf-1": "active",
            "leaf-2": "planned",
        }
        assert await stored_branch_status(db, branch.name) == BranchStatus.MERGED
        await verify_graph(db=db, kinds=[DEVICE_KIND, *INTERNAL_SCHEMA_NODE_KINDS])

    async def test_enumeration_whose_values_both_branches_changed_keeps_the_list_of_the_default_branch_that_the_reviewer_selects(
        self, db: InfrahubDatabase, client: InfrahubClient, default_branch_dataset: None
    ) -> None:
        branch = await client.branch.create(branch_name="role-values")
        await load_kinds(
            client, with_attribute_property(DEVICE, "role", enum=["leaf", "spine", "core"]), branch_name=branch.name
        )
        await load_kinds(
            client,
            with_attribute_property(DEVICE, "role", enum=["leaf", "spine", "edge"]),
            branch_name=registry.default_branch,
        )
        proposed_change = await _open_proposed_change(client, branch.name)

        [conflict] = await _conflicts(db, proposed_change.id)
        assert (conflict.kind, conflict.property_name) == ("SchemaAttribute", "enum")
        assert {branch_name: json.loads(value) for branch_name, value in conflict.values.items()} == {
            "main": ["leaf", "spine", "edge"],
            "role-values": ["leaf", "spine", "core"],
        }
        await _select_branch(client, conflict, "BASE_BRANCH")
        await _merge(proposed_change)

        assert await read_merge_application(client=client, db=db, source_branch=branch.name) == MergeApplication(
            status="APPLIED",
            steps=[
                MergeStep(
                    direction="DEFAULT_ON_BRANCH",
                    status="APPLIED",
                    schema_change="main:00007_testingdevice_role_update",
                    operations=["ELEMENT_PROPERTY TestingDevice.role.enum"],
                ),
                MergeStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="SKIPPED",
                    schema_change="role-values:00007_testingdevice_role_update",
                    left_out=[("ELEMENT_PROPERTY TestingDevice.role.enum", "CONFLICT_RESOLVED_FOR_DEFAULT_BRANCH")],
                ),
            ],
            final_validations=[
                MergeValidation(constraint_name="attribute.enum.update", path="schema/TestingDevice/role/enum")
            ],
        )
        assert _device_attribute("role").enum == ["leaf", "spine", "edge"]
        assert (await _stored_device_attribute(db, "role")).enum == ["leaf", "spine", "edge"]
        devices = await client.execute_graphql(query=DEVICE_ROLES_QUERY)
        assert {
            edge["node"]["name"]["value"]: edge["node"]["role"]["value"] for edge in devices[DEVICE_KIND]["edges"]
        } == {"leaf-1": "leaf", "leaf-2": None}
        assert await stored_branch_status(db, branch.name) == BranchStatus.MERGED
        await verify_graph(db=db, kinds=[DEVICE_KIND, *INTERNAL_SCHEMA_NODE_KINDS])
