"""The rebase of a branch whose nodes break a constraint of an element that the default branch renamed."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.rebase.errors import RebaseRolledBackError
from infrahub.core.registry import registry
from infrahub.core.schema import SchemaRoot
from infrahub.core.schema_change.constants import SCHEMA_CHANGE_VALIDATIONS_MAX_LIMIT
from infrahub.core.schema_change.enums import SchemaChangeApplicationStatus, SchemaChangeValidationResult
from infrahub.core.schema_change.factory import build_rebase_application_repository, build_schema_change_history_reader
from tests.component.core.agnostic_retirement.support import rebase_branch
from tests.helpers.branch_state import read_branch_state
from tests.helpers.schema_load import kind_definition, load_schema_on_branch, renamed_attribute, schema_file
from tests.node_creation import create_and_save

if TYPE_CHECKING:
    from fast_depends import Provider

    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase

BRANCH_NAME = "devices"
NAME: dict[str, Any] = {"name": "name", "kind": "Text"}
CODE: dict[str, Any] = {"name": "code", "kind": "Text", "optional": True}
TAG: dict[str, Any] = {"name": "tag", "kind": "Text", "optional": True, "unique": True}
PORTS: dict[str, Any] = {"name": "ports", "peer": "TestingPort", "cardinality": "many", "optional": True}
LOWER_CASE = {"parameters": {"regex": "^[a-z]+$"}}
FAILED_VALIDATIONS = (
    "The validation node.uniqueness_constraints.update of the kind 'TestingAsset' failed for 2 objects. "
    "The validation attribute.parameters.regex.update of the attribute 'code' of 'TestingCabinet' failed for 1 object. "
    "The validation attribute.parameters.regex.update of the attribute 'serial' of 'TestingDevice' failed for 1 object. "
    "The validation relationship.max_count.update of the relationship 'interfaces' of 'TestingSwitch' failed for 1 "
    "object."
)


async def _load(db: InfrahubDatabase, branch: Branch, *nodes: dict[str, Any]) -> None:
    await load_schema_on_branch(db=db, branch=branch, schema=SchemaRoot(**schema_file(*nodes)))


async def _rename_and_constrain(db: InfrahubDatabase, default_branch: Branch) -> None:
    """Rename an attribute, a kind and a relationship and constrain each one, and rename an attribute that is unique."""
    schema = registry.schema.get_schema_branch(name=default_branch.name)
    ports_id = schema.get(name="TestingSwitch", duplicate=False).get_relationship("ports").get_id()
    interfaces = {**PORTS, "id": ports_id, "name": "interfaces"}
    await _load(
        db,
        default_branch,
        kind_definition(
            "Device", attributes=[renamed_attribute(default_branch, "TestingDevice", CODE, new_name="serial")]
        ),
        kind_definition("Asset", attributes=[renamed_attribute(default_branch, "TestingAsset", TAG, new_name="label")]),
        kind_definition("Switch", relationships=[interfaces]),
        {"id": schema.get(name="TestingRack", duplicate=False).get_id(), "name": "Cabinet", "namespace": "Testing"},
    )
    await _load(
        db,
        default_branch,
        kind_definition("Device", attributes=[{**CODE, "name": "serial", **LOWER_CASE}]),
        kind_definition("Cabinet", attributes=[{**CODE, **LOWER_CASE}]),
        kind_definition("Switch", relationships=[{**interfaces, "max_count": 2}]),
    )


async def _read_failing_nodes(db: InfrahubDatabase, application_id: str) -> dict[str, list[str]]:
    """Return the failing nodes of each failed validation of the data, by its constraint and its kind.

    The positions of the stored validations follow each other without a gap or a repetition.
    """
    reader = build_schema_change_history_reader(db=db)
    pages = await reader.list_parent_validations(
        parent_ids=[application_id], limit=SCHEMA_CHANGE_VALIDATIONS_MAX_LIMIT, offset=0
    )
    validations = [caused.validation for caused in pages[application_id].validations]
    assert [validation.position for validation in validations] == list(range(len(validations)))
    failed = [validation for validation in validations if validation.result == SchemaChangeValidationResult.FAILED]
    failing_nodes = await reader.get_failing_nodes(validation_ids=[validation.uuid for validation in failed])
    return {
        f"{validation.constraint_name} {validation.schema_kind}": sorted(failing_nodes[validation.uuid].node_ids)
        for validation in failed
    }


async def test_rebase_is_rolled_back_until_the_nodes_of_the_branch_comply_with_the_renamed_elements(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_schema_db: None,
    dependency_provider: Provider,
) -> None:
    await _load(
        db,
        default_branch,
        kind_definition("Port", attributes=[NAME]),
        kind_definition("Device", attributes=[NAME, CODE]),
        kind_definition("Rack", attributes=[NAME, CODE]),
        kind_definition("Asset", attributes=[NAME, TAG]),
        kind_definition("Switch", attributes=[NAME], relationships=[PORTS]),
    )
    branch = await create_branch(db=db, branch_name=BRANCH_NAME)
    await _rename_and_constrain(db=db, default_branch=default_branch)
    default_asset = await create_and_save(
        db=db, branch=default_branch, schema="TestingAsset", name="default", label="a-1"
    )

    device = await create_and_save(db=db, branch=branch, schema="TestingDevice", name="device", code="ABC1")
    rack = await create_and_save(db=db, branch=branch, schema="TestingRack", name="rack", code="ABC1")
    asset = await create_and_save(db=db, branch=branch, schema="TestingAsset", name="branch", tag="a-1")
    ports = [await create_and_save(db=db, branch=branch, schema="TestingPort", name=f"port-{i}") for i in range(3)]
    switch = await create_and_save(db=db, branch=branch, schema="TestingSwitch", name="switch", ports=ports)
    before = await read_branch_state(db=db, branch_name=BRANCH_NAME)

    expected_text = (
        f"Failed to rebase branch '{BRANCH_NAME}': the final check failed. {FAILED_VALIDATIONS} The rebase was rolled "
        "back and the branch is unchanged. Fix the objects that fail these validations, and rebase the branch again."
    )
    with pytest.raises(RebaseRolledBackError, match=f"^{re.escape(expected_text)}$"):
        await rebase_branch(
            db=db, default_branch=default_branch, branch=branch, dependency_provider=dependency_provider
        )

    assert await read_branch_state(db=db, branch_name=BRANCH_NAME) == before
    stored = await build_rebase_application_repository(db=db).get_latest_merge_application(branch=BRANCH_NAME)
    assert stored is not None
    assert (stored.application.status, stored.application.error) == (
        SchemaChangeApplicationStatus.ROLLED_BACK,
        expected_text,
    )
    assert await _read_failing_nodes(db=db, application_id=stored.application.uuid) == {
        "attribute.parameters.regex.update TestingCabinet": [rack.id],
        "attribute.parameters.regex.update TestingDevice": [device.id],
        "node.uniqueness_constraints.update TestingAsset": sorted([asset.id, default_asset.id]),
        "relationship.max_count.update TestingSwitch": [switch.id],
    }

    for node_id, attribute, value in ((device.id, "code", "abc"), (rack.id, "code", "abc"), (asset.id, "tag", "b-1")):
        node = await NodeManager.get_one(db=db, branch=branch, id=node_id, raise_on_error=True)
        node.get_attribute(attribute).value = value
        await node.save(db=db)
    switch = await NodeManager.get_one(db=db, branch=branch, id=switch.id, raise_on_error=True)
    await switch.get_relationship("ports").update(db=db, data=[ports[0].id, ports[1].id])
    await switch.save(db=db)

    rebased = await rebase_branch(
        db=db, default_branch=default_branch, branch=branch, dependency_provider=dependency_provider
    )

    nodes = await NodeManager.get_many(db=db, branch=rebased, ids=[device.id, rack.id, asset.id, switch.id])
    assert {
        "serial": nodes[device.id].get_attribute("serial").value,
        "code": nodes[rack.id].get_attribute("code").value,
        "label": nodes[asset.id].get_attribute("label").value,
        "interfaces": sorted(await nodes[switch.id].get_relationship("interfaces").get_peers(db=db)),
    } == {"serial": "abc", "code": "abc", "label": "b-1", "interfaces": sorted([ports[0].id, ports[1].id])}
