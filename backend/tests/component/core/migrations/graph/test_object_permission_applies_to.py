from __future__ import annotations

from typing import TYPE_CHECKING

import ujson

from infrahub.core.constants import InfrahubKind, PermissionAction, PermissionDecision
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.migrations.graph.m088_object_permission_applies_to import Migration088
from infrahub.core.migrations.shared import MigrationInput
from infrahub.core.node import Node
from infrahub.core.protocols import CoreObjectPermission
from infrahub.core.query.node import NodeListGetAttributeQuery
from infrahub.core.timestamp import Timestamp
from tests.helpers.branch_rebase import rebase_branch_graph

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

# The permissions are written as an earlier release stored them: no `applies_to`, and a human-friendly ID without it.
REMOVE_APPLIES_TO = """
MATCH (:CoreObjectPermission)-[:HAS_ATTRIBUTE]->(applies_to:Attribute {name: "applies_to"})
DETACH DELETE applies_to
"""
STORED_HFID_VALUES = """
MATCH (:CoreObjectPermission)-[:HAS_ATTRIBUTE]->(:Attribute {name: "human_friendly_id"})-[:HAS_VALUE]->(av)
RETURN DISTINCT elementId(av) AS value_id, av.value AS value
"""
SET_STORED_HFID_VALUE = """
MATCH (av:AttributeValue)
WHERE elementId(av) = $value_id
SET av.value = $value
"""
PERMISSION_EDGES = """
MATCH (:CoreObjectPermission)-[:HAS_ATTRIBUTE]->(a:Attribute)-[r:HAS_VALUE]->(av)
WHERE a.name IN ["applies_to", "human_friendly_id"]
RETURN a.name AS name, av.value AS value, r.branch AS branch, r.status AS status, r.from AS from, r.to AS to
ORDER BY name, value, branch, from
"""


async def _create_permission(db: InfrahubDatabase, branch: Branch, name: str) -> Node:
    permission = await Node.init(db=db, schema=InfrahubKind.OBJECTPERMISSION, branch=branch)
    await permission.new(
        db=db,
        namespace="Infra",
        name=name,
        action=PermissionAction.UPDATE.value,
        decision=PermissionDecision.ALLOW_ALL.value,
    )
    await permission.save(db=db)
    return permission


async def _store_as_before_the_upgrade(db: InfrahubDatabase) -> None:
    await db.execute_query(query=REMOVE_APPLIES_TO)
    for record in await db.execute_query(query=STORED_HFID_VALUES):
        await db.execute_query(
            query=SET_STORED_HFID_VALUE,
            params={"value_id": record["value_id"], "value": ujson.dumps(ujson.loads(record["value"])[:-1])},
        )


async def _stored_hfid(db: InfrahubDatabase, branch: Branch, node_id: str, at: Timestamp | None = None) -> list[str]:
    query = await NodeListGetAttributeQuery.init(
        db=db, ids=[node_id], fields={"human_friendly_id": True}, branch=branch, at=at
    )
    await query.execute(db=db)
    value = query.get_attributes_group_by_node()[node_id].attrs["human_friendly_id"].value
    return ujson.loads(value) if isinstance(value, str) else value


async def _applies_to(db: InfrahubDatabase, branch: Branch, node_id: str) -> str:
    permission = await NodeManager.get_one(
        db=db, kind=CoreObjectPermission, id=node_id, branch=branch, raise_on_error=True
    )
    return permission.applies_to.value.value


async def _permission_edges(db: InfrahubDatabase) -> list[dict]:
    return [dict(record) for record in await db.execute_query(query=PERMISSION_EDGES)]


async def test_object_permissions_get_all_objects_on_each_branch(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
) -> None:
    """One permission is on the default branch, one is renamed on a branch, and one exists on that branch only."""
    device = await _create_permission(db=db, branch=default_branch, name="Device")
    renamed = await _create_permission(db=db, branch=default_branch, name="Interface")
    branch = await create_branch(db=db, branch_name="branch1")
    renamed_on_branch = await NodeManager.get_one(
        db=db, kind=CoreObjectPermission, id=renamed.id, branch=branch, raise_on_error=True
    )
    renamed_on_branch.name.value = "Port"
    await renamed_on_branch.save(db=db)
    branch_only = await _create_permission(db=db, branch=branch, name="Circuit")
    await _store_as_before_the_upgrade(db=db)
    before_upgrade = Timestamp()
    assert await _stored_hfid(db=db, branch=default_branch, node_id=device.id) == ["Infra", "Device", "update", "6"]

    result = await Migration088().execute(migration_input=MigrationInput(db=db))
    await rebase_branch_graph(db=db, branch=branch)
    branch_result = await Migration088().execute_against_branch(migration_input=MigrationInput(db=db), branch=branch)
    edges_after = await _permission_edges(db=db)
    second_result = await Migration088().execute(migration_input=MigrationInput(db=db))
    second_branch_result = await Migration088().execute_against_branch(
        migration_input=MigrationInput(db=db), branch=branch
    )

    assert [result.errors, branch_result.errors, second_result.errors, second_branch_result.errors] == [[], [], [], []]
    assert await _permission_edges(db=db) == edges_after

    expected_hfids = {
        (default_branch.name, device.id): ["Infra", "Device", "update", "6", "all_objects"],
        (default_branch.name, renamed.id): ["Infra", "Interface", "update", "6", "all_objects"],
        (branch.name, device.id): ["Infra", "Device", "update", "6", "all_objects"],
        (branch.name, renamed.id): ["Infra", "Port", "update", "6", "all_objects"],
        (branch.name, branch_only.id): ["Infra", "Circuit", "update", "6", "all_objects"],
    }
    branches = {default_branch.name: default_branch, branch.name: branch}
    stored_hfids = {
        (branch_name, node_id): await _stored_hfid(db=db, branch=branches[branch_name], node_id=node_id)
        for branch_name, node_id in expected_hfids
    }
    assert stored_hfids == expected_hfids
    for (branch_name, node_id), hfid in expected_hfids.items():
        assert await _applies_to(db=db, branch=branches[branch_name], node_id=node_id) == "all_objects"
        found = await NodeManager.get_one_by_hfid(
            db=db, kind=CoreObjectPermission, hfid=hfid, branch=branches[branch_name], raise_on_error=True
        )
        assert found.id == node_id

    assert await _stored_hfid(db=db, branch=default_branch, node_id=device.id, at=before_upgrade) == [
        "Infra",
        "Device",
        "update",
        "6",
    ]
