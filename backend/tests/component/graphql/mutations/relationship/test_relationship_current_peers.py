from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from infrahub.core.constants import InfrahubKind, RelationshipCardinality, RelationshipKind
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.node.create import create_node
from infrahub.core.query.relationship import RelationshipGetPeerQuery
from infrahub.core.schema import AttributeSchema, NodeSchema, RelationshipSchema, SchemaRoot
from infrahub.core.utils import count_relationships
from infrahub.graphql.initialization import prepare_graphql_params
from tests.helpers.db_query_counter import CountingInfrahubDatabase
from tests.helpers.graphql import graphql
from tests.helpers.schema import load_schema

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase


async def test_add_and_remove_read_only_the_named_members_of_a_group(
    db: InfrahubDatabase, default_branch: Branch, car_person_generics_data: dict[str, Node]
) -> None:
    c1 = car_person_generics_data["c1"]
    c2 = car_person_generics_data["c2"]
    c3 = car_person_generics_data["c3"]
    p1 = car_person_generics_data["p1"]
    group = await Node.init(db=db, schema=InfrahubKind.STANDARDGROUP)
    await group.new(db=db, name="group1", members=[c1, c2, c3])
    await group.save(db=db)

    query = """
    mutation Update($id: String!, $added: [RelatedNodeInput!], $removed: [RelatedNodeInput!]) {
        RelationshipAdd(data: { id: $id, name: "members", nodes: $added }) { ok }
        RelationshipRemove(data: { id: $id, name: "members", nodes: $removed }) { ok }
    }
    """
    default_branch.update_schema_hash()
    counting_db = CountingInfrahubDatabase.from_db(db=db)
    gql_params = await prepare_graphql_params(db=counting_db, branch=default_branch)
    counting_db.reset_counts()

    result = await graphql(
        schema=gql_params.schema,
        source=query,
        context_value=gql_params.context,
        variable_values={
            "id": group.id,
            "added": [{"id": c1.id}, {"id": p1.id}],
            "removed": [{"id": c2.id}],
        },
    )

    assert result.errors is None
    # The add finds three members and the remove four, and each reads the one that it names.
    assert counting_db.count_for(RelationshipGetPeerQuery.name) == 2
    assert counting_db.rows_for(RelationshipGetPeerQuery.name) == 2
    reloaded = await NodeManager.get_one(db=db, id=group.id, branch=default_branch, raise_on_error=True)
    members = await reloaded.get_relationship(name="members").get_relationships(db=db)
    assert sorted(member.get_peer_id() for member in members) == sorted([c1.id, c3.id, p1.id])


async def test_add_of_a_current_peer_named_by_its_hfid_changes_nothing(
    db: InfrahubDatabase, default_branch: Branch, person_jack_tags_main: Node
) -> None:
    query = """
    mutation Add($id: String!, $nodes: [RelatedNodeInput!]) {
        RelationshipAdd(data: { id: $id, name: "tags", nodes: $nodes }) { ok }
    }
    """
    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=default_branch)
    relationships_before = await count_relationships(db=db)

    result = await graphql(
        schema=gql_params.schema,
        source=query,
        context_value=gql_params.context,
        variable_values={"id": person_jack_tags_main.id, "nodes": [{"hfid": ["Blue"], "kind": InfrahubKind.TAG}]},
    )

    assert result.errors is None
    assert await count_relationships(db=db) == relationships_before


@pytest.fixture
async def panel_schema(db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: None) -> None:
    room = NodeSchema(
        name="Room", namespace="Test", attributes=[AttributeSchema(name="name", kind="Text", unique=True)]
    )
    panel = NodeSchema(
        name="Panel",
        namespace="Test",
        attributes=[AttributeSchema(name="name", kind="Text", unique=True)],
        relationships=[
            RelationshipSchema(
                name="rooms",
                peer="TestRoom",
                kind=RelationshipKind.GENERIC,
                optional=False,
                cardinality=RelationshipCardinality.MANY,
            )
        ],
    )
    await load_schema(db=db, schema=SchemaRoot(nodes=[room, panel]), branch_name=default_branch.name)


async def test_remove_of_one_of_two_peers_of_a_profile_when_a_node_requires_the_relationship(
    db: InfrahubDatabase, default_branch: Branch, panel_schema: None
) -> None:
    rooms = []
    for name in ("room-1", "room-2"):
        room = await Node.init(db=db, schema="TestRoom", branch=default_branch)
        await room.new(db=db, name=name)
        await room.save(db=db)
        rooms.append(room)
    profile = await Node.init(db=db, schema="ProfileTestPanel", branch=default_branch)
    await profile.new(db=db, profile_name="panel-profile", profile_priority=10, rooms=rooms)
    await profile.save(db=db)

    panel = await create_node(
        db=db,
        branch=default_branch,
        schema=db.schema.get_node_schema(name="TestPanel", branch=default_branch),
        data={"name": {"value": "panel-1"}, "profiles": [{"id": profile.id}]},
    )
    stored_panel = await NodeManager.get_one(db=db, id=panel.id, branch=default_branch, raise_on_error=True)
    inherited = await stored_panel.get_relationship(name="rooms").get_relationships(db=db)
    assert {rel.get_peer_id() for rel in inherited} == {room.id for room in rooms}

    query = """
    mutation Remove($profile: String!, $room: String!) {
        RelationshipRemove(data: { id: $profile, name: "rooms", nodes: [{ id: $room }] }) { ok }
    }
    """
    gql_params = await prepare_graphql_params(db=db, branch=default_branch)

    result = await graphql(
        schema=gql_params.schema,
        source=query,
        context_value=gql_params.context,
        variable_values={"profile": profile.id, "room": rooms[0].id},
    )

    assert result.errors is None
    stored_profile = await NodeManager.get_one(db=db, id=profile.id, branch=default_branch, raise_on_error=True)
    remaining = await stored_profile.get_relationship(name="rooms").get_relationships(db=db)
    assert [rel.get_peer_id() for rel in remaining] == [rooms[1].id]
