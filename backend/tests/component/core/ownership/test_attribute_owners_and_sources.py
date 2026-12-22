from uuid import uuid4

import pytest

from infrahub.core.branch import Branch
from infrahub.core.constants import InfrahubKind, MetadataOptions
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.ownership.constants import SOURCES_IDS_FILTER
from infrahub.core.ownership.fields import ATTRIBUTE_OWNERS_PROPERTY, owner_list_value
from infrahub.core.ownership.models import (
    INHERIT,
    NODE_SOURCES_HOLDER,
    HolderKey,
    HolderList,
    HolderVertex,
    StoredOwnerState,
)
from infrahub.core.ownership.repository import OwnershipRepository
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.timestamp import Timestamp
from infrahub.database import InfrahubDatabase
from infrahub.database.validation import verify_graph
from infrahub.exceptions import ValidationError
from tests.helpers.ownership import USER_ID, add_node, create_groups, set_owners

NAME_HOLDER = HolderKey(vertex=HolderVertex.ATTRIBUTE, attribute="name")
NAME_SOURCES_HOLDER = HolderKey(vertex=HolderVertex.ATTRIBUTE, holds=HolderList.SOURCES, attribute="name")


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


async def _stored(db: InfrahubDatabase, branch: Branch, node_id: str, holder: HolderKey) -> StoredOwnerState:
    stored = await OwnershipRepository(db=db, branch=branch, at=None).read(node_ids=[node_id], attributes=True)
    return stored[node_id].get(holder)


async def _single_owner_id(db: InfrahubDatabase, branch: Branch, node_id: str) -> str | None:
    person = await NodeManager.get_one(
        db=db, branch=branch, id=node_id, include_metadata=MetadataOptions.OWNER, raise_on_error=True
    )
    return person.name.owner_id


async def _single_source_id(db: InfrahubDatabase, branch: Branch, node_id: str) -> str | None:
    person = await NodeManager.get_one(
        db=db, branch=branch, id=node_id, include_metadata=MetadataOptions.SOURCE, raise_on_error=True
    )
    return person.name.source_id


async def _deleted_node_id(db: InfrahubDatabase) -> str:
    node = await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name="deleted-team")
    await node.delete(db=db)
    return node.id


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


async def test_attribute_gives_a_single_owner_only_when_it_has_exactly_one_own_owner(
    db: InfrahubDatabase, default_branch: Branch, groups: list[str]
) -> None:
    person = await add_node(db=db, kind="TestPerson", name="John")

    await _write(db=db, branch=default_branch, node_id=person.id, holder=NAME_HOLDER, owner_ids=tuple(groups[:2]))
    assert await _stored(db, default_branch, person.id, NAME_HOLDER) == StoredOwnerState(owner_ids=tuple(groups[:2]))
    assert await _single_owner_id(db, default_branch, person.id) is None

    await _write(db=db, branch=default_branch, node_id=person.id, holder=NAME_HOLDER, owner_ids=(groups[2],))
    assert await _single_owner_id(db, default_branch, person.id) == groups[2]

    await _write(db=db, branch=default_branch, node_id=person.id, holder=NAME_HOLDER, owner_ids=())
    assert await _stored(db, default_branch, person.id, NAME_HOLDER) == StoredOwnerState(owner_ids=())
    assert await _single_owner_id(db, default_branch, person.id) is None
    await verify_graph(db=db)


async def test_write_of_the_single_owner_replaces_all_own_owners_and_a_clear_sets_the_attribute_to_inherit(
    db: InfrahubDatabase, default_branch: Branch, groups: list[str]
) -> None:
    person = await add_node(db=db, kind="TestPerson", name="John")
    await _write(db=db, branch=default_branch, node_id=person.id, holder=NAME_HOLDER, owner_ids=tuple(groups[:2]))

    person = await NodeManager.get_one(db=db, id=person.id, raise_on_error=True)
    person.name.owner = groups[2]
    await person.save(db=db)
    assert await _stored(db, default_branch, person.id, NAME_HOLDER) == StoredOwnerState(owner_ids=(groups[2],))
    assert await _single_owner_id(db, default_branch, person.id) == groups[2]

    person = await NodeManager.get_one(db=db, id=person.id, include_metadata=MetadataOptions.OWNER, raise_on_error=True)
    person.name.clear_owner()
    await person.save(db=db)
    assert await _stored(db, default_branch, person.id, NAME_HOLDER) == INHERIT
    assert await _single_owner_id(db, default_branch, person.id) is None
    await verify_graph(db=db)


@pytest.mark.parametrize("owner_count", [pytest.param(2, id="two_own_owners"), pytest.param(0, id="no_owner")])
async def test_clear_of_the_single_owner_sets_inherit_when_the_attribute_has_no_single_owner(
    db: InfrahubDatabase, default_branch: Branch, groups: list[str], owner_count: int
) -> None:
    person = await add_node(db=db, kind="TestPerson", name="John")
    owner_ids = tuple(groups[:owner_count])
    await _write(db=db, branch=default_branch, node_id=person.id, holder=NAME_HOLDER, owner_ids=owner_ids)
    assert await _single_owner_id(db, default_branch, person.id) is None

    person = await NodeManager.get_one(db=db, id=person.id, include_metadata=MetadataOptions.OWNER, raise_on_error=True)
    person.name.clear_owner()
    await person.save(db=db)

    assert await _stored(db, default_branch, person.id, NAME_HOLDER) == INHERIT
    change = person.node_changelog.attributes["name"].properties[ATTRIBUTE_OWNERS_PROPERTY]
    assert (change.value, change.value_previous) == (None, owner_list_value(owner_ids=owner_ids))
    await verify_graph(db=db)


@pytest.mark.parametrize("owner_count", [pytest.param(2, id="two_own_owners"), pytest.param(0, id="no_owner")])
async def test_write_of_the_single_owner_records_the_stored_list_that_it_replaces(
    db: InfrahubDatabase, default_branch: Branch, groups: list[str], owner_count: int
) -> None:
    person = await add_node(db=db, kind="TestPerson", name="John")
    owner_ids = tuple(groups[:owner_count])
    await _write(db=db, branch=default_branch, node_id=person.id, holder=NAME_HOLDER, owner_ids=owner_ids)
    assert await _single_owner_id(db, default_branch, person.id) is None

    person = await NodeManager.get_one(db=db, id=person.id, include_metadata=MetadataOptions.OWNER, raise_on_error=True)
    person.name.owner = groups[2]
    await person.save(db=db)

    assert await _stored(db, default_branch, person.id, NAME_HOLDER) == StoredOwnerState(owner_ids=(groups[2],))
    change = person.node_changelog.attributes["name"].properties[ATTRIBUTE_OWNERS_PROPERTY]
    assert (change.value, change.value_previous) == (
        owner_list_value(owner_ids=(groups[2],)),
        owner_list_value(owner_ids=owner_ids),
    )
    await verify_graph(db=db)


async def test_write_of_the_single_owner_on_a_branch_hides_the_owners_of_the_default_branch_on_that_branch_only(
    db: InfrahubDatabase, default_branch: Branch, groups: list[str]
) -> None:
    person = await add_node(db=db, kind="TestPerson", name="John")
    await _write(db=db, branch=default_branch, node_id=person.id, holder=NAME_HOLDER, owner_ids=tuple(groups[:2]))
    branch = await create_branch(branch_name="branch2", db=db)

    person_on_branch = await NodeManager.get_one(db=db, branch=branch, id=person.id, raise_on_error=True)
    person_on_branch.name.owner = groups[2]
    await person_on_branch.save(db=db)

    assert await _stored(db, branch, person.id, NAME_HOLDER) == StoredOwnerState(owner_ids=(groups[2],))
    assert await _single_owner_id(db, branch, person.id) == groups[2]
    assert await _stored(db, default_branch, person.id, NAME_HOLDER) == StoredOwnerState(owner_ids=tuple(groups[:2]))
    assert await _single_owner_id(db, default_branch, person.id) is None
    await verify_graph(db=db)


async def test_sources_of_a_node_are_stored_and_filter_the_list_before_pagination(
    db: InfrahubDatabase, default_branch: Branch, groups: list[str]
) -> None:
    persons = [await add_node(db=db, kind="TestPerson", name=f"person-{index}") for index in range(4)]
    for person in persons[:3]:
        await _write(
            db=db, branch=default_branch, node_id=person.id, holder=NODE_SOURCES_HOLDER, owner_ids=tuple(groups[:2])
        )
    await _write(db=db, branch=default_branch, node_id=persons[2].id, holder=NODE_SOURCES_HOLDER, owner_ids=None)
    branch = await create_branch(branch_name="branch2", db=db)
    await _write(db=db, branch=branch, node_id=persons[3].id, holder=NODE_SOURCES_HOLDER, owner_ids=(groups[0],))

    assert await _stored(db, default_branch, persons[0].id, NODE_SOURCES_HOLDER) == StoredOwnerState(
        owner_ids=tuple(groups[:2])
    )
    assert await _stored(db, default_branch, persons[2].id, NODE_SOURCES_HOLDER) == INHERIT

    filters = {SOURCES_IDS_FILTER: groups[:2]}
    pages = [
        await NodeManager.query(
            db=db, schema="TestPerson", branch=default_branch, filters=filters, limit=1, offset=offset
        )
        for offset in range(3)
    ]
    assert [[node.id for node in page] for page in pages] == [[persons[0].id], [persons[1].id], []]
    assert await NodeManager.count(db=db, schema="TestPerson", branch=default_branch, filters=filters) == 2
    assert await NodeManager.count(db=db, schema="TestPerson", branch=branch, filters=filters) == 3
    assert (
        await NodeManager.count(
            db=db, schema="TestPerson", branch=default_branch, filters={SOURCES_IDS_FILTER: [groups[2]]}
        )
        == 0
    )
    await verify_graph(db=db)


async def test_filter_by_each_owner_of_an_attribute_with_two_owners_on_a_branch_finds_the_node(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    car_person_schema: SchemaBranch,
) -> None:
    group_ids = await create_groups(db=db)
    person = await add_node(db=db, kind="TestPerson", name="John")
    holder = HolderKey(vertex=HolderVertex.ATTRIBUTE, attribute="name")
    await set_owners(db=db, branch=default_branch, node_id=person.id, owner_ids=(group_ids["dc-emea"],), holder=holder)
    branch = await create_branch(db=db, branch_name="two-owners")
    owner_ids = (group_ids["dc-emea"], group_ids["security"])
    await set_owners(db=db, branch=branch, node_id=person.id, owner_ids=owner_ids, holder=holder)

    found = {
        owner_id: [
            node.id
            for node in await NodeManager.query(
                db=db, schema="TestPerson", branch=branch, filters={"name__owner__id": owner_id}
            )
        ]
        for owner_id in owner_ids
    }

    assert found == {owner_id: [person.id] for owner_id in owner_ids}


async def test_filter_by_each_source_of_an_attribute_with_two_sources_on_a_branch_finds_the_node(
    db: InfrahubDatabase, default_branch: Branch, groups: list[str]
) -> None:
    person = await add_node(db=db, kind="TestPerson", name="John")
    await _write(db=db, branch=default_branch, node_id=person.id, holder=NAME_SOURCES_HOLDER, owner_ids=(groups[0],))
    branch = await create_branch(db=db, branch_name="two-sources")
    source_ids = (groups[0], groups[1])
    await _write(db=db, branch=branch, node_id=person.id, holder=NAME_SOURCES_HOLDER, owner_ids=source_ids)

    found = {
        source_id: [
            node.id
            for node in await NodeManager.query(
                db=db, schema="TestPerson", branch=branch, filters={"name__source__id": source_id}
            )
        ]
        for source_id in source_ids
    }

    assert found == {source_id: [person.id] for source_id in source_ids}


async def test_attribute_holds_several_sources_and_gives_a_single_source_only_when_it_has_exactly_one(
    db: InfrahubDatabase, default_branch: Branch, groups: list[str]
) -> None:
    person = await add_node(db=db, kind="TestPerson", name="John")

    await _write(
        db=db, branch=default_branch, node_id=person.id, holder=NAME_SOURCES_HOLDER, owner_ids=tuple(groups[:2])
    )
    assert await _stored(db, default_branch, person.id, NAME_SOURCES_HOLDER) == StoredOwnerState(
        owner_ids=tuple(groups[:2])
    )
    assert await _stored(db, default_branch, person.id, NAME_HOLDER) == INHERIT
    assert await _stored(db, default_branch, person.id, NODE_SOURCES_HOLDER) == INHERIT
    assert await _single_source_id(db, default_branch, person.id) is None

    await _write(db=db, branch=default_branch, node_id=person.id, holder=NAME_SOURCES_HOLDER, owner_ids=(groups[2],))
    assert await _stored(db, default_branch, person.id, NAME_SOURCES_HOLDER) == StoredOwnerState(owner_ids=(groups[2],))
    assert await _single_source_id(db, default_branch, person.id) == groups[2]

    await _write(db=db, branch=default_branch, node_id=person.id, holder=NAME_SOURCES_HOLDER, owner_ids=())
    assert await _stored(db, default_branch, person.id, NAME_SOURCES_HOLDER) == INHERIT
    assert await _single_source_id(db, default_branch, person.id) is None
    await verify_graph(db=db)


async def test_attribute_created_with_a_source_holds_it_as_the_only_entry_of_its_sources(
    db: InfrahubDatabase, default_branch: Branch, groups: list[str]
) -> None:
    person = await add_node(db=db, kind="TestPerson", name={"value": "John", "source": groups[0]})

    assert await _stored(db, default_branch, person.id, NAME_SOURCES_HOLDER) == StoredOwnerState(owner_ids=(groups[0],))
    assert await _single_source_id(db, default_branch, person.id) == groups[0]


async def test_write_of_the_single_source_replaces_all_sources_of_the_attribute(
    db: InfrahubDatabase, default_branch: Branch, groups: list[str]
) -> None:
    person = await add_node(db=db, kind="TestPerson", name="John")
    await _write(
        db=db, branch=default_branch, node_id=person.id, holder=NAME_SOURCES_HOLDER, owner_ids=tuple(groups[:2])
    )

    person = await NodeManager.get_one(db=db, id=person.id, raise_on_error=True)
    person.name.source = groups[2]
    await person.save(db=db)

    assert await _stored(db, default_branch, person.id, NAME_SOURCES_HOLDER) == StoredOwnerState(owner_ids=(groups[2],))
    assert await _single_source_id(db, default_branch, person.id) == groups[2]
    change = person.node_changelog.attributes["name"].properties["source"]
    assert (change.value, change.value_previous) == (groups[2], None)
    await verify_graph(db=db)


@pytest.mark.parametrize(
    "source_is_deleted", [pytest.param(True, id="deleted_node"), pytest.param(False, id="unknown_id")]
)
async def test_update_with_a_source_that_is_not_an_active_node_is_refused_before_any_write(
    db: InfrahubDatabase, default_branch: Branch, groups: list[str], source_is_deleted: bool
) -> None:
    person = await add_node(db=db, kind="TestPerson", name={"value": "John", "source": groups[0]})
    bad_id = await _deleted_node_id(db=db) if source_is_deleted else str(uuid4())
    person = await NodeManager.get_one(db=db, id=person.id, raise_on_error=True)
    person.height.value = 180
    person.name.source = bad_id

    with pytest.raises(ValidationError) as exc:
        await person.save(db=db)

    assert exc.value.message == f"Source not found: {bad_id} at name.source"
    stored = await NodeManager.get_one(
        db=db, branch=default_branch, id=person.id, include_metadata=MetadataOptions.SOURCE, raise_on_error=True
    )
    assert (stored.height.value, stored.name.source_id) == (None, groups[0])
    assert await _stored(db, default_branch, person.id, NAME_SOURCES_HOLDER) == StoredOwnerState(owner_ids=(groups[0],))


async def test_save_of_one_attribute_with_a_deleted_source_is_refused(
    db: InfrahubDatabase, default_branch: Branch, groups: list[str]
) -> None:
    person = await add_node(db=db, kind="TestPerson", name={"value": "John", "source": groups[0]})
    deleted_id = await _deleted_node_id(db=db)
    person = await NodeManager.get_one(db=db, id=person.id, raise_on_error=True)
    person.name.source = deleted_id

    with pytest.raises(ValidationError) as exc:
        await person.name.save(db=db)

    assert exc.value.message == f"Source not found: {deleted_id} at name.source"
    assert await _stored(db, default_branch, person.id, NAME_SOURCES_HOLDER) == StoredOwnerState(owner_ids=(groups[0],))


async def test_update_of_a_node_whose_source_was_deleted_keeps_the_source(
    db: InfrahubDatabase, default_branch: Branch, groups: list[str]
) -> None:
    source = await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name="deleted-team")
    person = await add_node(db=db, kind="TestPerson", name={"value": "John", "source": source.id})
    await source.delete(db=db)
    person = await NodeManager.get_one(
        db=db, branch=default_branch, id=person.id, include_metadata=MetadataOptions.SOURCE, raise_on_error=True
    )

    person.height.value = 180
    await person.save(db=db)

    stored = await NodeManager.get_one(
        db=db, branch=default_branch, id=person.id, include_metadata=MetadataOptions.SOURCE, raise_on_error=True
    )
    assert (stored.height.value, stored.name.source_id) == (180, source.id)


@pytest.mark.parametrize("source_count", [pytest.param(1, id="one_source"), pytest.param(2, id="two_sources")])
async def test_clear_of_the_single_source_removes_all_sources_of_the_attribute(
    db: InfrahubDatabase, default_branch: Branch, groups: list[str], source_count: int
) -> None:
    person = await add_node(db=db, kind="TestPerson", name="John")
    await _write(
        db=db,
        branch=default_branch,
        node_id=person.id,
        holder=NAME_SOURCES_HOLDER,
        owner_ids=tuple(groups[:source_count]),
    )

    person = await NodeManager.get_one(
        db=db, id=person.id, include_metadata=MetadataOptions.SOURCE, raise_on_error=True
    )
    person.name.clear_source()
    await person.save(db=db)

    assert await _stored(db, default_branch, person.id, NAME_SOURCES_HOLDER) == INHERIT
    assert await _single_source_id(db, default_branch, person.id) is None
    name, value_previous = (
        ("source", groups[0]) if source_count == 1 else ("sources", owner_list_value(owner_ids=tuple(groups[:2])))
    )
    change = person.node_changelog.attributes["name"].properties[name]
    assert (change.value, change.value_previous) == (None, value_previous)
    await verify_graph(db=db)


async def test_write_of_the_single_source_on_a_branch_hides_the_sources_of_the_default_branch_on_that_branch_only(
    db: InfrahubDatabase, default_branch: Branch, groups: list[str]
) -> None:
    person = await add_node(db=db, kind="TestPerson", name="John")
    await _write(
        db=db, branch=default_branch, node_id=person.id, holder=NAME_SOURCES_HOLDER, owner_ids=tuple(groups[:2])
    )
    branch = await create_branch(branch_name="branch2", db=db)

    person_on_branch = await NodeManager.get_one(db=db, branch=branch, id=person.id, raise_on_error=True)
    person_on_branch.name.source = groups[2]
    await person_on_branch.save(db=db)

    assert await _stored(db, branch, person.id, NAME_SOURCES_HOLDER) == StoredOwnerState(owner_ids=(groups[2],))
    assert await _single_source_id(db, branch, person.id) == groups[2]
    assert await _stored(db, default_branch, person.id, NAME_SOURCES_HOLDER) == StoredOwnerState(
        owner_ids=tuple(groups[:2])
    )
    assert await _single_source_id(db, default_branch, person.id) is None
    await verify_graph(db=db)


async def test_delete_of_a_node_closes_every_source_of_its_attributes(
    db: InfrahubDatabase, default_branch: Branch, groups: list[str]
) -> None:
    person = await add_node(db=db, kind="TestPerson", name="John")
    await _write(
        db=db, branch=default_branch, node_id=person.id, holder=NAME_SOURCES_HOLDER, owner_ids=tuple(groups[:2])
    )
    branch = await create_branch(branch_name="branch2", db=db)

    person_on_branch = await NodeManager.get_one(db=db, branch=branch, id=person.id, raise_on_error=True)
    await person_on_branch.delete(db=db)
    records = await db.execute_query(
        query="""
        MATCH (:Attribute {uuid: $attribute_id})-[r:HAS_SOURCE {branch: $branch, status: "deleted"}]->(source)
        RETURN source.uuid AS source_id
        ORDER BY source_id
        """,
        params={"attribute_id": person.name.id, "branch": branch.name},
    )
    assert [record["source_id"] for record in records] == groups[:2]

    person = await NodeManager.get_one(db=db, id=person.id, raise_on_error=True)
    await person.delete(db=db)
    await verify_graph(db=db)
