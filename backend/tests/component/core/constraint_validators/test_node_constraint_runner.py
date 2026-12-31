from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from infrahub.core.constants import InfrahubKind
from infrahub.core.constraint.node.runner import NodeConstraintRunner
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.query.node import NodeListGetAttributeQuery, NodeListGetInfoQuery
from infrahub.core.relationship.model import PeerWithRelationshipMetadata
from infrahub.core.timestamp import Timestamp
from infrahub.dependencies.registry import get_component_registry
from tests.helpers.db_query_counter import CountingInfrahubDatabase

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase


async def test_check_reads_the_peer_of_a_new_node_as_of_the_time_of_the_node(
    db: InfrahubDatabase, default_branch: Branch, animal_person_schema: SchemaBranch
) -> None:
    owner = await Node.init(db=db, schema="TestPerson", branch=default_branch)
    await owner.new(db=db, name="Alice")
    await owner.save(db=db)
    before_rename = Timestamp()
    owner.name.value = "Alicia"
    await owner.save(db=db)

    dog = await Node.init(db=db, schema="TestDog", branch=default_branch, at=before_rename)
    await dog.new(db=db, name="Rocky", breed="Labrador", owner=owner.id)
    runner = await get_component_registry().get_component(NodeConstraintRunner, db=db, branch=default_branch)
    await runner.check(node=dog)
    await dog.save(db=db, at=before_rename)

    assert await dog.get_hfid(db=db) == ["Alice", "Rocky"]


async def test_check_reads_a_newly_set_peer_as_of_the_update_that_set_it(
    db: InfrahubDatabase, default_branch: Branch, animal_person_schema: SchemaBranch
) -> None:
    first_owner = await Node.init(db=db, schema="TestPerson", branch=default_branch)
    await first_owner.new(db=db, name="Alice")
    await first_owner.save(db=db)
    second_owner = await Node.init(db=db, schema="TestPerson", branch=default_branch)
    await second_owner.new(db=db, name="Bob")
    await second_owner.save(db=db)
    dog = await Node.init(db=db, schema="TestDog", branch=default_branch)
    await dog.new(db=db, name="Rocky", breed="Labrador", owner=first_owner.id)
    await dog.save(db=db)

    # The node is read before its future peer is renamed, as a mutation that waits for a lock reads it.
    stored_dog = await NodeManager.get_one(db=db, id=dog.id, branch=default_branch, raise_on_error=True)
    second_owner.name.value = "Bobby"
    await second_owner.save(db=db)

    await stored_dog.owner.update(db=db, data=second_owner.id)
    runner = await get_component_registry().get_component(NodeConstraintRunner, db=db, branch=default_branch)
    await runner.check(node=stored_dog, field_filters=["owner"])
    await stored_dog.save(db=db, fields=["owner"])

    assert await stored_dog.get_hfid(db=db) == ["Bobby", "Rocky"]


@pytest.mark.parametrize("states_peer_kind", [False, True])
async def test_check_of_an_updated_relationship_reads_only_the_added_peers(
    db: InfrahubDatabase,
    default_branch: Branch,
    person_jack_tags_main: Node,
    tag_blue_main: Node,
    tag_red_main: Node,
    tag_black_main: Node,
    states_peer_kind: bool,
) -> None:
    person = await NodeManager.get_one(db=db, id=person_jack_tags_main.id, branch=default_branch, raise_on_error=True)
    added_tag = PeerWithRelationshipMetadata(
        peer=tag_black_main.id, peer_kind=InfrahubKind.TAG if states_peer_kind else None
    )
    await person.tags.update(db=db, data=[{"id": tag_blue_main.id}, {"id": tag_red_main.id}, added_tag])

    counting_db = CountingInfrahubDatabase.from_db(db=db)
    runner = await get_component_registry().get_component(NodeConstraintRunner, db=counting_db, branch=default_branch)
    await runner.check(node=person, field_filters=["tags"])
    await person.save(db=db, fields=["tags"])

    # The person already has the blue and the red tag, and only the display label of the black one is read.
    assert counting_db.rows_for(NodeListGetInfoQuery.name) == 1
    assert counting_db.rows_for(NodeListGetAttributeQuery.name) == 1
    changelog = person.node_changelog.relationships["tags"]
    assert [(peer.peer_id, peer.peer_kind) for peer in changelog.peer_entries()] == [
        (tag_black_main.id, InfrahubKind.TAG)
    ]
    stored_person = await NodeManager.get_one(db=db, id=person.id, branch=default_branch, raise_on_error=True)
    assert set(await stored_person.tags.get_peers(db=db)) == {tag_blue_main.id, tag_red_main.id, tag_black_main.id}
