from dataclasses import replace

import pytest

from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.constants import InfrahubKind
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.ownership.models import (
    INHERIT,
    NODE_HOLDER,
    HolderKey,
    HolderKind,
    StoredNodeOwnership,
    StoredOwnerState,
    field_holder,
)
from infrahub.core.ownership.repository import OwnershipRepository
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.timestamp import Timestamp
from infrahub.database import InfrahubDatabase
from infrahub.database.validation import verify_graph
from tests.helpers.ownership import USER_ID, add_node

RELATIONSHIP = "cars_driven"


async def _write(
    db: InfrahubDatabase, branch: Branch, node_id: str, holder: HolderKey, owner_ids: tuple[str, ...] | None
) -> None:
    await OwnershipRepository(db=db, branch=branch, at=None).write(
        node_id=node_id,
        holder=holder,
        state=StoredOwnerState(owner_ids=owner_ids),
        write_branch=branch,
        at=Timestamp(),
        user_id=USER_ID,
    )


async def _stored(db: InfrahubDatabase, branch: Branch, node_id: str) -> StoredNodeOwnership:
    return (await OwnershipRepository(db=db, branch=branch, at=None).read(node_ids=[node_id], attributes=True))[node_id]


async def _count_field_sets(db: InfrahubDatabase, node_id: str) -> int:
    records = await db.execute_query(
        query="MATCH (:Node {uuid: $node_id})-[:HAS_LINEAGE_SET]->(s:LineageSet) RETURN count(DISTINCT s) AS sets",
        params={"node_id": node_id},
    )
    return records[0]["sets"]


@pytest.fixture
def owners_holder(default_branch: Branch, car_person_schema: SchemaBranch) -> HolderKey:
    holder = field_holder(
        schema=registry.schema.get(name="TestPerson", branch=default_branch, duplicate=False), field_name=RELATIONSHIP
    )
    assert holder is not None
    return holder


@pytest.fixture
def sources_holder(owners_holder: HolderKey) -> HolderKey:
    return replace(owners_holder, kind=HolderKind.SOURCES)


@pytest.fixture
async def groups(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch, car_person_schema: None
) -> list[str]:
    return sorted(
        [
            (await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name=name)).id
            for name in ("dc-emea", "network-emea", "security")
        ]
    )


@pytest.fixture
async def person(db: InfrahubDatabase, groups: list[str]) -> Node:
    return await add_node(db=db, kind="TestPerson", name="John")


async def test_first_source_of_a_relationship_creates_its_set_and_the_relationship_keeps_inheriting_its_owners(
    db: InfrahubDatabase,
    default_branch: Branch,
    groups: list[str],
    person: Node,
    owners_holder: HolderKey,
    sources_holder: HolderKey,
) -> None:
    assert await _count_field_sets(db=db, node_id=person.id) == 0

    await _write(db=db, branch=default_branch, node_id=person.id, holder=sources_holder, owner_ids=tuple(groups[:2]))

    assert await _count_field_sets(db=db, node_id=person.id) == 1
    stored = await _stored(db=db, branch=default_branch, node_id=person.id)
    assert stored.holders == {sources_holder: StoredOwnerState(owner_ids=tuple(groups[:2]))}
    assert stored.get(owners_holder) == INHERIT

    await _write(db=db, branch=default_branch, node_id=person.id, holder=owners_holder, owner_ids=(groups[2],))

    assert await _count_field_sets(db=db, node_id=person.id) == 1
    stored = await _stored(db=db, branch=default_branch, node_id=person.id)
    assert stored.holders == {
        sources_holder: StoredOwnerState(owner_ids=tuple(groups[:2])),
        owners_holder: StoredOwnerState(owner_ids=(groups[2],)),
    }
    await verify_graph(db=db)


@pytest.mark.parametrize("cleared", [pytest.param(None, id="null"), pytest.param((), id="empty_list")])
async def test_clear_of_the_sources_of_a_relationship_keeps_its_owners(
    db: InfrahubDatabase,
    default_branch: Branch,
    groups: list[str],
    person: Node,
    owners_holder: HolderKey,
    sources_holder: HolderKey,
    cleared: tuple[str, ...] | None,
) -> None:
    await _write(db=db, branch=default_branch, node_id=person.id, holder=owners_holder, owner_ids=())
    await _write(db=db, branch=default_branch, node_id=person.id, holder=sources_holder, owner_ids=tuple(groups[:2]))

    await _write(db=db, branch=default_branch, node_id=person.id, holder=sources_holder, owner_ids=cleared)

    stored = await _stored(db=db, branch=default_branch, node_id=person.id)
    assert stored.holders == {owners_holder: StoredOwnerState(owner_ids=())}
    assert await _count_field_sets(db=db, node_id=person.id) == 1
    await verify_graph(db=db)


async def test_sources_of_a_relationship_stay_when_its_last_peer_is_removed(
    db: InfrahubDatabase, default_branch: Branch, groups: list[str], person: Node, sources_holder: HolderKey
) -> None:
    car = await add_node(db=db, kind="TestCar", name="Volvo", owner=person, driver=person)
    await _write(db=db, branch=default_branch, node_id=person.id, holder=sources_holder, owner_ids=tuple(groups[:2]))

    car = await NodeManager.get_one(db=db, id=car.id, raise_on_error=True)
    await car.driver.update(db=db, data=None)
    await car.save(db=db)

    person = await NodeManager.get_one(db=db, id=person.id, raise_on_error=True)
    assert await person.cars_driven.get_peers(db=db) == {}
    stored = await _stored(db=db, branch=default_branch, node_id=person.id)
    assert stored.get(sources_holder) == StoredOwnerState(owner_ids=tuple(groups[:2]))
    await verify_graph(db=db)


async def test_sources_of_a_relationship_written_on_a_branch_apply_to_that_branch_only(
    db: InfrahubDatabase, default_branch: Branch, groups: list[str], person: Node, sources_holder: HolderKey
) -> None:
    await _write(db=db, branch=default_branch, node_id=person.id, holder=sources_holder, owner_ids=tuple(groups[:2]))
    branch = await create_branch(branch_name="branch2", db=db)

    await _write(db=db, branch=branch, node_id=person.id, holder=sources_holder, owner_ids=(groups[2],))

    branch_stored = await _stored(db=db, branch=branch, node_id=person.id)
    assert branch_stored.get(sources_holder) == StoredOwnerState(owner_ids=(groups[2],))
    default_stored = await _stored(db=db, branch=default_branch, node_id=person.id)
    assert default_stored.get(sources_holder) == StoredOwnerState(owner_ids=tuple(groups[:2]))
    assert await _count_field_sets(db=db, node_id=person.id) == 1
    await verify_graph(db=db)


async def test_delete_of_a_node_closes_every_source_of_its_relationships(
    db: InfrahubDatabase, default_branch: Branch, groups: list[str], person: Node, sources_holder: HolderKey
) -> None:
    await _write(db=db, branch=default_branch, node_id=person.id, holder=sources_holder, owner_ids=tuple(groups[:2]))
    await _write(db=db, branch=default_branch, node_id=person.id, holder=NODE_HOLDER, owner_ids=(groups[2],))
    branch = await create_branch(branch_name="branch2", db=db)

    person_on_branch = await NodeManager.get_one(db=db, branch=branch, id=person.id, raise_on_error=True)
    await person_on_branch.delete(db=db)
    query = """
    MATCH (:Node {uuid: $node_id})-[:HAS_LINEAGE_SET]->(:LineageSet)-[r:HAS_SOURCE]->(source)
    WHERE r.branch = $branch AND (r.status = "deleted" OR r.to IS NOT NULL)
    WITH DISTINCT r, source
    RETURN source.uuid AS source_id
    ORDER BY source_id
    """
    records = await db.execute_query(query=query, params={"node_id": person.id, "branch": branch.name})
    assert [record["source_id"] for record in records] == groups[:2]

    person = await NodeManager.get_one(db=db, id=person.id, raise_on_error=True)
    await person.delete(db=db)
    records = await db.execute_query(query=query, params={"node_id": person.id, "branch": default_branch.name})
    assert [record["source_id"] for record in records] == groups[:2]
    await verify_graph(db=db)
