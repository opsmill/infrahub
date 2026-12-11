from rich.console import Console

from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.constants import InfrahubKind, MetadataOptions
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.migrations.graph.m085_prepare_owners_and_sources import Migration085
from infrahub.core.migrations.shared import MigrationInput
from infrahub.core.ownership.models import NODE_HOLDER, HolderKey
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.timestamp import Timestamp
from infrahub.database import InfrahubDatabase
from tests.helpers.ownership import ADD_LINK_OWNER, add_node, add_owner_edge, set_owners

CLOSE_LINK_OWNER = """
MATCH (:Node {uuid: $node_id})-[:IS_RELATED]-(:Relationship)-[r:HAS_OWNER]->(:Node {uuid: $owner_id})
WHERE r.branch = $branch AND r.status = "active" AND r.to IS NULL
SET r.to = $at
"""
# The read of a link owner of the release before the upgrade, which the current release does not run.
READ_LINK_OWNER = """
MATCH (link:Relationship {uuid: $link_id})
OPTIONAL MATCH (link)-[r:HAS_OWNER]->(owner:Node)
WHERE %(branch_filter)s
WITH r, owner
ORDER BY r.branch_level DESC, r.from DESC, r.status ASC
LIMIT 1
RETURN CASE WHEN r.status = "active" THEN owner.uuid ELSE NULL END AS owner_id
"""
EDGES = """
MATCH (holder)-[r:HAS_OWNER|HAS_SOURCE]->(peer)
RETURN labels(holder) AS holder_labels, type(r) AS edge_type, peer.uuid AS peer_id, r.branch AS branch,
    r.status AS status, r.from AS from, r.to AS to
ORDER BY edge_type, peer_id, branch, from, status
"""


async def _edges(db: InfrahubDatabase) -> list[dict]:
    return [dict(record) for record in await db.execute_query(query=EDGES)]


def _link_owner_edges(edges: list[dict]) -> list[dict]:
    return [edge for edge in edges if edge["edge_type"] == "HAS_OWNER" and "Relationship" in edge["holder_labels"]]


def _other_edges(edges: list[dict]) -> list[dict]:
    return [edge for edge in edges if edge not in _link_owner_edges(edges)]


async def _link(
    db: InfrahubDatabase, branch: Branch, node_id: str, field_name: str, at: Timestamp | None = None
) -> tuple[str | None, str | None]:
    """Return the owner and the source of the one link of the field, as the branch reads them."""
    node = await NodeManager.get_one(
        db=db,
        branch=branch,
        id=node_id,
        at=at,
        include_metadata=MetadataOptions.SOURCE,
        raise_on_error=True,
    )
    links = await node.get_relationship(name=field_name).get_relationships(db=db)
    assert len(links) == 1
    branch_filter, params = branch.get_query_filter_path(at=Timestamp(at))
    result = await db.execute_query(
        query=READ_LINK_OWNER % {"branch_filter": branch_filter}, params={**params, "link_id": links[0].id}
    )
    source_id = None if links[0].source_id is None else str(links[0].source_id)
    return result[0]["owner_id"], source_id


async def _close_link_owner(db: InfrahubDatabase, branch: Branch, node_id: str, owner_id: str) -> None:
    await db.execute_query(
        query=CLOSE_LINK_OWNER,
        params={"node_id": node_id, "owner_id": owner_id, "branch": branch.name, "at": Timestamp().to_string()},
    )


async def test_link_owners_are_closed_on_every_branch_and_readable_before_the_upgrade(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    car_person_schema: SchemaBranch,
) -> None:
    group = await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name="network-team")
    branch_group = await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name="branch-team")
    source = await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name="source-team")
    person = await add_node(db=db, kind="TestPerson", name="John")
    cars: dict[str, str] = {}
    for name in ("replaced-on-branch", "inherited", "closed-before-the-branch"):
        car = await add_node(
            db=db,
            kind="TestCar",
            name=name,
            color={"value": "#000000", "owner": group.id},
            owner={"id": person.id, "_relation__source": source.id},
        )
        cars[name] = car.id
        await add_owner_edge(db=db, query=ADD_LINK_OWNER, branch=default_branch, node_id=car.id, owner_id=group.id)
    await _close_link_owner(db=db, branch=default_branch, node_id=cars["closed-before-the-branch"], owner_id=group.id)
    car_schema = registry.schema.get_node_schema(name="TestCar", branch=default_branch)
    for holder in (NODE_HOLDER, HolderKey.for_field(schema=car_schema, field_name="owner")):
        assert holder is not None
        await set_owners(db=db, branch=default_branch, node_id=cars["inherited"], owner_ids=(group.id,), holder=holder)
    branch = await create_branch(db=db, branch_name="branch1")
    # An owner write of an earlier release on a branch left the owner edge of the default branch open.
    await add_owner_edge(
        db=db, query=ADD_LINK_OWNER, branch=branch, node_id=cars["replaced-on-branch"], owner_id=branch_group.id
    )
    before_upgrade = Timestamp()
    edges_before = await _edges(db=db)
    links_before = {
        (read_branch.name, name): await _link(db=db, branch=read_branch, node_id=car_id, field_name="owner")
        for read_branch in (default_branch, branch)
        for name, car_id in cars.items()
    }
    assert links_before == {
        ("main", "replaced-on-branch"): (group.id, source.id),
        ("main", "inherited"): (group.id, source.id),
        ("main", "closed-before-the-branch"): (None, source.id),
        ("branch1", "replaced-on-branch"): (branch_group.id, source.id),
        ("branch1", "inherited"): (group.id, source.id),
        ("branch1", "closed-before-the-branch"): (None, source.id),
    }

    console = Console(width=1000, log_time=False, log_path=False)
    with console.capture() as capture:
        result = await Migration085().execute(migration_input=MigrationInput(db=db, console=console))
    edges_after = await _edges(db=db)
    with console.capture() as second_capture:
        second_result = await Migration085().execute(migration_input=MigrationInput(db=db, console=console))

    assert result.errors == []
    assert result.nbr_migrations_executed == 3
    assert second_result.errors == []
    assert second_result.nbr_migrations_executed == 0
    assert await _edges(db=db) == edges_after
    assert [line.rstrip() for line in capture.get().splitlines()] == [
        "Attributes that a repository owns, before the close: 0",
        "Closed 0 owner edge(s) from attributes to repositories.",
        "Closed 3 owner edge(s) from links.",
        "  relationship testcar__testperson, branch branch1: 1",
        "  relationship testcar__testperson, branch main: 2",
    ]
    assert [line.rstrip() for line in second_capture.get().splitlines()] == [
        "Attributes that a repository owns, before the close: 0",
        "Closed 0 owner edge(s) from attributes to repositories.",
        "Closed 0 owner edge(s) from links.",
    ]

    assert {
        (read_branch.name, name): await _link(db=db, branch=read_branch, node_id=car_id, field_name="owner")
        for read_branch in (default_branch, branch)
        for name, car_id in cars.items()
    } == dict.fromkeys(links_before, (None, source.id))
    assert {
        (read_branch.name, name): await _link(
            db=db, branch=read_branch, node_id=car_id, field_name="owner", at=before_upgrade
        )
        for read_branch in (default_branch, branch)
        for name, car_id in cars.items()
    } == links_before

    # The owners of nodes, attributes and sets, and every source edge, do not change.
    assert _other_edges(edges_after) == _other_edges(edges_before)
    link_owners_after = _link_owner_edges(edges_after)
    assert [edge for edge in link_owners_after if edge["status"] == "active" and edge["to"] is None] == []
    # No edge is deleted: only the three open edges get a `to` time.
    changed = [
        (before, after)
        for before, after in zip(
            _link_owner_edges(edges_before),
            [edge for edge in link_owners_after if edge["status"] == "active"],
            strict=True,
        )
        if before != after
    ]
    assert len(changed) == 3
    assert all(before == {**after, "to": None} for before, after in changed)
    # The branch reads the two open edges of the default branch that started before it.
    assert [(edge["peer_id"], edge["branch"]) for edge in link_owners_after if edge["status"] == "deleted"] == [
        (group.id, branch.name),
        (group.id, branch.name),
    ]


async def test_branch_made_before_the_upgrade_reads_no_global_link_owner_after_the_upgrade(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
) -> None:
    global_branch = registry.get_global_branch()
    owner = await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name="owner-team")
    role = await add_node(db=db, kind=InfrahubKind.ACCOUNTROLE, name="admin")
    group = await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name="network-team", roles=[role])
    await add_owner_edge(db=db, query=ADD_LINK_OWNER, branch=global_branch, node_id=group.id, owner_id=owner.id)
    branch = await create_branch(db=db, branch_name="branch1")
    before_upgrade = Timestamp()
    for read_branch in (default_branch, branch):
        assert await _link(db=db, branch=read_branch, node_id=group.id, field_name="roles") == (owner.id, None)

    result = await Migration085().execute(migration_input=MigrationInput(db=db))
    edges_after = await _edges(db=db)
    second_result = await Migration085().execute(migration_input=MigrationInput(db=db))

    assert result.errors == []
    assert second_result.errors == []
    assert await _edges(db=db) == edges_after
    for read_branch in (default_branch, branch):
        assert await _link(db=db, branch=read_branch, node_id=group.id, field_name="roles") == (None, None)
        assert await _link(db=db, branch=read_branch, node_id=group.id, field_name="roles", at=before_upgrade) == (
            owner.id,
            None,
        )
    hidden = [(edge["peer_id"], edge["branch"]) for edge in edges_after if edge["status"] == "deleted"]
    assert hidden == [(owner.id, global_branch.name)]


async def test_link_owner_that_the_default_branch_closed_after_the_branch_start_is_hidden_on_the_branch(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    car_person_schema: SchemaBranch,
) -> None:
    group = await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name="network-team")
    person = await add_node(db=db, kind="TestPerson", name="John")
    car = await add_node(db=db, kind="TestCar", name="volt", color={"value": "#000000"}, owner=person.id)
    await add_owner_edge(db=db, query=ADD_LINK_OWNER, branch=default_branch, node_id=car.id, owner_id=group.id)
    branch = await create_branch(db=db, branch_name="branch1")
    await _close_link_owner(db=db, branch=default_branch, node_id=car.id, owner_id=group.id)
    before_upgrade = Timestamp()
    assert await _link(db=db, branch=default_branch, node_id=car.id, field_name="owner") == (None, None)
    assert await _link(db=db, branch=branch, node_id=car.id, field_name="owner") == (group.id, None)

    result = await Migration085().execute(migration_input=MigrationInput(db=db))

    assert result.errors == []
    assert await _link(db=db, branch=branch, node_id=car.id, field_name="owner") == (None, None)
    assert await _link(db=db, branch=branch, node_id=car.id, field_name="owner", at=before_upgrade) == (group.id, None)
