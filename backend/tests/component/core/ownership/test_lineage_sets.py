import pytest

from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.constants import InfrahubKind
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.ownership.fields import NODE_OWNERS_FIELD, owner_list_value
from infrahub.core.ownership.models import NODE_HOLDER, HolderKey, StoredOwnerState, field_holder
from infrahub.core.ownership.repository import OwnershipRepository
from infrahub.core.ownership.writer import OwnershipWriter
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.timestamp import Timestamp
from infrahub.database import InfrahubDatabase
from infrahub.database.validation import GraphCheck, collect_graph_violations, verify_graph
from infrahub.exceptions import QueryError
from tests.helpers.ownership import USER_ID, read_owners


@pytest.fixture
async def group_ids(db: InfrahubDatabase, register_core_models_schema: SchemaBranch) -> list[str]:
    ids: list[str] = []
    for name in ("dc-emea", "network-emea"):
        group = await Node.init(db=db, schema=InfrahubKind.ACCOUNTGROUP)
        await group.new(db=db, name=name)
        await group.save(db=db)
        ids.append(group.id)
    return ids


@pytest.fixture
async def person(db: InfrahubDatabase, default_branch: Branch, car_person_schema: SchemaBranch) -> Node:
    node = await Node.init(db=db, schema="TestPerson")
    await node.new(db=db, name="John")
    await node.save(db=db)
    return node


def _holder(default_branch: Branch, field_name: str) -> HolderKey:
    schema = registry.schema.get(name="TestPerson", branch=default_branch, duplicate=False)
    holder = field_holder(schema=schema, field_name=field_name)
    assert holder is not None
    return holder


async def _write(
    db: InfrahubDatabase,
    branch: Branch,
    node_id: str,
    holder: HolderKey,
    owner_ids: list[str],
    at: Timestamp | None = None,
) -> None:
    await OwnershipRepository(db=db, branch=branch, at=None).write(
        node_id=node_id,
        holder=holder,
        state=StoredOwnerState(owner_ids=tuple(owner_ids)),
        write_branch=branch,
        at=at or Timestamp(),
        user_id=USER_ID,
    )


async def _count_field_sets(db: InfrahubDatabase, node_id: str) -> int:
    records = await db.execute_query(
        query="MATCH (:Node {uuid: $node_id})-[:HAS_LINEAGE_SET]->(s:LineageSet) RETURN count(DISTINCT s) AS sets",
        params={"node_id": node_id},
    )
    return records[0]["sets"]


async def test_write_of_a_repeated_owner_creates_one_edge(
    db: InfrahubDatabase, default_branch: Branch, person: Node, group_ids: list[str]
) -> None:
    owner_id = group_ids[0]
    await _write(db=db, branch=default_branch, node_id=person.id, holder=NODE_HOLDER, owner_ids=[owner_id, owner_id])

    await _write(db=db, branch=default_branch, node_id=person.id, holder=NODE_HOLDER, owner_ids=group_ids[1:])

    assert await read_owners(db=db, branch=default_branch, node_id=person.id, holder=NODE_HOLDER) == tuple(
        group_ids[1:]
    )


async def test_writer_records_a_repeated_owner_once_in_the_changelog(
    db: InfrahubDatabase, default_branch: Branch, person: Node, group_ids: list[str]
) -> None:
    owner_id = group_ids[0]
    writer = OwnershipWriter(repository=OwnershipRepository(db=db, branch=default_branch, at=None))

    await writer.apply(
        node=person,
        holder=NODE_HOLDER,
        state=StoredOwnerState(owner_ids=(owner_id, owner_id)),
        at=Timestamp(),
        user_id=USER_ID,
    )

    assert person.node_changelog.attributes[NODE_OWNERS_FIELD].value == owner_list_value(owner_ids=(owner_id,))


async def test_write_reuses_a_set_that_has_another_property(
    db: InfrahubDatabase, default_branch: Branch, person: Node, group_ids: list[str]
) -> None:
    holder = _holder(default_branch=default_branch, field_name="cars")
    await _write(db=db, branch=default_branch, node_id=person.id, holder=holder, owner_ids=group_ids[:1])
    await db.execute_query(query='MATCH (s:LineageSet) SET s.note = "not part of the key"')

    await _write(db=db, branch=default_branch, node_id=person.id, holder=holder, owner_ids=group_ids[1:])

    assert await _count_field_sets(db=db, node_id=person.id) == 1
    assert await read_owners(db=db, branch=default_branch, node_id=person.id, holder=holder) == tuple(group_ids[1:])


async def test_graph_validation_reports_two_sets_with_the_same_key(
    db: InfrahubDatabase, default_branch: Branch, person: Node, group_ids: list[str]
) -> None:
    holder = _holder(default_branch=default_branch, field_name="cars")
    await _write(db=db, branch=default_branch, node_id=person.id, holder=holder, owner_ids=group_ids[:1])
    await verify_graph(db=db, kinds=["TestPerson"])

    await db.execute_query(
        query="""
MATCH (n:Node {uuid: $node_id})-[e:HAS_LINEAGE_SET]->(s:LineageSet)
CREATE (n)-[copy:HAS_LINEAGE_SET]->(duplicate:LineageSet)
SET duplicate = properties(s), copy = properties(e)
""",
        params={"node_id": person.id},
    )

    violations = await collect_graph_violations(db=db, kinds=["TestPerson"])
    assert [violation.check for violation in violations] == [GraphCheck.DUPLICATE_LINEAGE_SETS]
    assert person.id in violations[0].message


async def test_node_delete_closes_each_owner_edge_of_its_attributes_and_sets(
    db: InfrahubDatabase, default_branch: Branch, person: Node, group_ids: list[str]
) -> None:
    for field_name in ("name", "cars"):
        await _write(
            db=db,
            branch=default_branch,
            node_id=person.id,
            holder=_holder(default_branch=default_branch, field_name=field_name),
            owner_ids=group_ids,
        )

    await person.delete(db=db)

    records = await db.execute_query(
        query="""
MATCH (:Node {uuid: $node_id})-[:HAS_ATTRIBUTE|HAS_LINEAGE_SET]->(holder)-[r:HAS_OWNER]->(:Node)
WHERE r.status = "active" AND r.to IS NULL
RETURN count(r) AS open_edges
""",
        params={"node_id": person.id},
    )
    assert records[0]["open_edges"] == 0
    await verify_graph(db=db, kinds=["TestPerson"])


async def test_graph_validation_reports_an_open_owner_edge_of_a_set_of_a_deleted_node(
    db: InfrahubDatabase, default_branch: Branch, person: Node, group_ids: list[str]
) -> None:
    holder = _holder(default_branch=default_branch, field_name="cars")
    await _write(db=db, branch=default_branch, node_id=person.id, holder=holder, owner_ids=group_ids[:1])
    await person.delete(db=db)
    await verify_graph(db=db, kinds=["TestPerson"])

    await db.execute_query(
        query="""
MATCH (:Node {uuid: $node_id})-[:HAS_LINEAGE_SET]->(:LineageSet)-[r:HAS_OWNER]->(:Node)
SET r.to = NULL
""",
        params={"node_id": person.id},
    )

    violations = await collect_graph_violations(db=db, kinds=["TestPerson"])
    assert [violation.check for violation in violations] == [GraphCheck.ORPHANED_ACTIVE_EDGES]
    assert "HAS_OWNER edge on LineageSet 'testcar__testperson'" in violations[0].message


@pytest.mark.parametrize(
    ("field_name", "on_branch"),
    [
        pytest.param(field_name, on_branch, id=f"{branch_id}-{field_name or 'node'}")
        for branch_id, on_branch in (("default-branch", False), ("branch", True))
        for field_name in (None, "name")
    ],
)
async def test_owner_write_at_a_time_before_a_committed_node_delete_fails(
    db: InfrahubDatabase,
    default_branch: Branch,
    person: Node,
    group_ids: list[str],
    field_name: str | None,
    on_branch: bool,
) -> None:
    branch = await create_branch(db=db, branch_name="write-before-delete") if on_branch else default_branch
    holder = _holder(default_branch=default_branch, field_name=field_name) if field_name else NODE_HOLDER
    # A write takes its time before a delete of the node commits.
    write_at = Timestamp()
    node = await NodeManager.get_one(db=db, branch=branch, id=person.id, raise_on_error=True)
    await node.delete(db=db)

    with pytest.raises(QueryError):
        await _write(db=db, branch=branch, node_id=person.id, holder=holder, owner_ids=group_ids[:1], at=write_at)

    records = await db.execute_query(
        query="""
MATCH (n:Node {uuid: $node_id})
MATCH (h)-[r:HAS_OWNER|HAS_LINEAGE_SET]->()
WHERE (h = n OR EXISTS { (n)-[:HAS_ATTRIBUTE|HAS_LINEAGE_SET]->(h) })
AND r.status = "active" AND r.to IS NULL
RETURN count(r) AS open_edges
""",
        params={"node_id": person.id},
    )
    assert records[0]["open_edges"] == 0
    await verify_graph(db=db, kinds=["TestPerson"])


LATER_WRITE_CASES = [
    pytest.param(field_name, on_branch, id=f"{branch_id}-{field_name or 'node'}")
    for branch_id, on_branch in (("default-branch", False), ("branch", True))
    for field_name in (None, "name", "cars")
]


async def _open_owner_edges(db: InfrahubDatabase, node_id: str) -> int:
    records = await db.execute_query(
        query="""
MATCH (n:Node {uuid: $node_id})
MATCH (h)-[r:HAS_OWNER|HAS_LINEAGE_SET]->()
WHERE (h = n OR EXISTS { (n)-[:HAS_ATTRIBUTE|HAS_LINEAGE_SET]->(h) })
AND r.status = "active" AND r.to IS NULL
RETURN count(r) AS open_edges
""",
        params={"node_id": node_id},
    )
    return records[0]["open_edges"]


@pytest.mark.parametrize(("field_name", "on_branch"), LATER_WRITE_CASES)
async def test_owner_write_at_a_time_before_a_committed_owner_write_fails(
    db: InfrahubDatabase,
    default_branch: Branch,
    person: Node,
    group_ids: list[str],
    field_name: str | None,
    on_branch: bool,
) -> None:
    branch = await create_branch(db=db, branch_name="write-before-write") if on_branch else default_branch
    holder = _holder(default_branch=default_branch, field_name=field_name) if field_name else NODE_HOLDER
    # A write can take its time before another write of the node commits.
    write_at = Timestamp()
    await _write(db=db, branch=branch, node_id=person.id, holder=holder, owner_ids=group_ids[1:])

    with pytest.raises(QueryError):
        await _write(db=db, branch=branch, node_id=person.id, holder=holder, owner_ids=group_ids[:1], at=write_at)

    assert await read_owners(db=db, branch=branch, node_id=person.id, holder=holder) == tuple(group_ids[1:])


@pytest.mark.parametrize(("field_name", "on_branch"), LATER_WRITE_CASES)
async def test_node_delete_at_a_time_before_a_committed_owner_write_leaves_no_open_owner_edge(
    db: InfrahubDatabase,
    default_branch: Branch,
    person: Node,
    group_ids: list[str],
    field_name: str | None,
    on_branch: bool,
) -> None:
    branch = await create_branch(db=db, branch_name="delete-before-write") if on_branch else default_branch
    holder = _holder(default_branch=default_branch, field_name=field_name) if field_name else NODE_HOLDER
    # A delete can take its time from its caller, before an owner write of the node commits.
    delete_at = Timestamp()
    await _write(db=db, branch=branch, node_id=person.id, holder=holder, owner_ids=group_ids[:1])
    node = await NodeManager.get_one(db=db, branch=branch, id=person.id, raise_on_error=True)

    await node.delete(db=db, at=delete_at)

    assert await _open_owner_edges(db=db, node_id=person.id) == 0


async def test_owner_write_on_a_branch_ignores_a_later_node_delete_on_the_default_branch(
    db: InfrahubDatabase, default_branch: Branch, person: Node, group_ids: list[str]
) -> None:
    branch = await create_branch(db=db, branch_name="write-before-main-delete")
    write_at = Timestamp()
    await person.delete(db=db)

    await _write(db=db, branch=branch, node_id=person.id, holder=NODE_HOLDER, owner_ids=group_ids[:1], at=write_at)

    assert await read_owners(db=db, branch=branch, node_id=person.id, holder=NODE_HOLDER) == tuple(group_ids[:1])
