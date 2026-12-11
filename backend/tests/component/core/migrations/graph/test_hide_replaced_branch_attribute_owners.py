import pytest

from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.constants import InfrahubKind, MetadataOptions
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.migrations.graph.m085_prepare_owners_and_sources import Migration085
from infrahub.core.migrations.graph.m085_prepare_owners_and_sources.queries import (
    HideReplacedBranchAttributeOwnersQuery,
)
from infrahub.core.migrations.shared import MigrationInput
from infrahub.core.ownership.models import HolderKey, HolderList, HolderVertex
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.timestamp import Timestamp
from infrahub.database import InfrahubDatabase
from tests.component.core.diff.merge.conftest import get_diff_coordinator, get_diff_merger
from tests.helpers.ownership import add_node, create_car, read_owners

# An owner or source edge as an earlier release stored it: a write on a branch left the edge of the default branch
# active.
ADD_OWNER_EDGE = """
MATCH (:Node {uuid: $node_id})-[:HAS_ATTRIBUTE]->(a:Attribute {name: "color"})
MATCH (owner:Node {uuid: $owner_id})
CREATE (a)-[:%(edge_type)s {branch: $branch, branch_level: $branch_level, status: "active", from: $at, to: $to}]->(owner)
"""
# The close of an owner edge, as an earlier release stored a change or a removal of the owner.
CLOSE_OWNER_EDGE = """
MATCH (:Node {uuid: $node_id})-[:HAS_ATTRIBUTE]->(:Attribute {name: "color"})-[r:HAS_OWNER]->(:Node {uuid: $owner_id})
WHERE r.branch = $branch AND r.status = "active" AND r.to IS NULL
SET r.to = $at
"""
ACTIVE_OWNERS = """
MATCH (:Node {uuid: $node_id})-[:HAS_ATTRIBUTE]->(a:Attribute {name: "color"})
MATCH (a)-[r:%(edge_type)s]->(owner:Node)
WHERE %(branch_filter)s
WITH owner, r
ORDER BY r.branch_level DESC, r.from DESC, r.status ASC
WITH owner, head(collect(r)) AS latest
WHERE latest.status = "active"
RETURN owner.uuid AS owner_id
"""
SOURCE_EDGE_TYPE = "HAS_SOURCE"
# An owner or source write of an earlier release on the default branch left the global edge of the create active.
ADD_COMMIT_EDGE = """
MATCH (:Node {uuid: $node_id})-[:HAS_ATTRIBUTE]->(a:Attribute {name: "commit"})
MATCH (peer:Node {uuid: $peer_id})
CREATE (a)-[:%(edge_type)s {branch: $branch, branch_level: 1, status: "active", from: $at}]->(peer)
"""
DELETED_EDGES = """
MATCH (:Attribute)-[r:%(edge_type)s {status: "deleted"}]->(owner:Node)
RETURN owner.uuid AS owner_id, r.branch AS branch, r.from AS from
ORDER BY owner_id, branch, from
"""


async def _add_owner_edge(
    db: InfrahubDatabase,
    branch: Branch,
    node_id: str,
    owner_id: str,
    to: Timestamp | None = None,
    edge_type: str = "HAS_OWNER",
) -> None:
    await db.execute_query(
        query=ADD_OWNER_EDGE % {"edge_type": edge_type},
        params={
            "node_id": node_id,
            "owner_id": owner_id,
            "branch": branch.name,
            "branch_level": branch.hierarchy_level,
            "at": Timestamp().to_string(),
            "to": to.to_string() if to else None,
        },
    )


async def _active_owner_ids(
    db: InfrahubDatabase, branch: Branch, node_id: str, at: Timestamp | None = None, edge_type: str = "HAS_OWNER"
) -> set[str]:
    branch_filter, params = branch.get_query_filter_path(at=at)
    records = await db.execute_query(
        query=ACTIVE_OWNERS % {"branch_filter": branch_filter, "edge_type": edge_type},
        params={**params, "node_id": node_id},
    )
    return {record["owner_id"] for record in records}


async def _deleted_edges(db: InfrahubDatabase, edge_type: str = "HAS_OWNER") -> list[dict]:
    return [dict(record) for record in await db.execute_query(query=DELETED_EDGES % {"edge_type": edge_type})]


async def test_default_branch_owner_closed_after_the_branch_start_is_hidden_on_the_branch(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    car_person_schema: SchemaBranch,
) -> None:
    """The branch is not rebased, so it still reads the owner edge that the default branch closed."""
    main_owner = await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name="main-owner")
    branch_owner = await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name="branch-owner")
    person = await add_node(db=db, kind="TestPerson", name="John")
    car = await create_car(db=db, name="volt", person=person, owner_id=main_owner.id)
    branch = await create_branch(db=db, branch_name="branch1")
    await _add_owner_edge(db=db, branch=branch, node_id=car.id, owner_id=branch_owner.id)
    await db.execute_query(
        query=CLOSE_OWNER_EDGE,
        params={
            "node_id": car.id,
            "owner_id": main_owner.id,
            "branch": default_branch.name,
            "at": Timestamp().to_string(),
        },
    )
    assert await _active_owner_ids(db=db, branch=branch, node_id=car.id) == {main_owner.id, branch_owner.id}

    result = await Migration085().execute(migration_input=MigrationInput(db=db))
    deleted_edges = await _deleted_edges(db=db)
    second_result = await Migration085().execute(migration_input=MigrationInput(db=db))

    assert result.errors == []
    assert second_result.errors == []
    assert [(edge["owner_id"], edge["branch"]) for edge in deleted_edges] == [(main_owner.id, branch.name)]
    assert await _deleted_edges(db=db) == deleted_edges
    assert await _active_owner_ids(db=db, branch=branch, node_id=car.id) == {branch_owner.id}
    assert await _active_owner_ids(db=db, branch=default_branch, node_id=car.id) == set()


async def test_default_branch_owner_closed_before_the_branch_start_gets_no_deleted_edge(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    car_person_schema: SchemaBranch,
) -> None:
    main_owner = await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name="main-owner")
    branch_owner = await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name="branch-owner")
    person = await add_node(db=db, kind="TestPerson", name="John")
    car = await create_car(db=db, name="volt", person=person)
    await _add_owner_edge(db=db, branch=default_branch, node_id=car.id, owner_id=main_owner.id, to=Timestamp())
    branch = await create_branch(db=db, branch_name="branch1")
    await _add_owner_edge(db=db, branch=branch, node_id=car.id, owner_id=branch_owner.id)

    result = await Migration085().execute(migration_input=MigrationInput(db=db))

    assert result.errors == []
    assert await _deleted_edges(db=db) == []
    assert await _active_owner_ids(db=db, branch=branch, node_id=car.id) == {branch_owner.id}


async def test_owner_that_the_branch_wrote_first_and_then_replaced_is_hidden(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    car_person_schema: SchemaBranch,
) -> None:
    main_owner = await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name="main-owner")
    branch_owner = await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name="branch-owner")
    person = await add_node(db=db, kind="TestPerson", name="John")
    car = await create_car(db=db, name="volt", person=person, owner_id=main_owner.id)
    branch = await create_branch(db=db, branch_name="branch1")
    await _add_owner_edge(db=db, branch=branch, node_id=car.id, owner_id=main_owner.id, to=Timestamp())
    await _add_owner_edge(db=db, branch=branch, node_id=car.id, owner_id=branch_owner.id)

    result = await Migration085().execute(migration_input=MigrationInput(db=db))

    assert result.errors == []
    assert await _active_owner_ids(db=db, branch=branch, node_id=car.id) == {branch_owner.id}


@pytest.mark.parametrize(
    ("kind", "extra"),
    [
        pytest.param(InfrahubKind.REPOSITORY, {}, id="repository"),
        pytest.param(InfrahubKind.READONLYREPOSITORY, {"ref": "main"}, id="read-only-repository"),
    ],
)
async def test_repository_that_the_branch_replaced_gets_no_deleted_edge(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    car_person_schema: SchemaBranch,
    kind: str,
    extra: dict[str, str],
) -> None:
    repository = await add_node(db=db, kind=kind, name="repo01", location="git@github.com:user/repo01.git", **extra)
    branch_owner = await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name="branch-owner")
    person = await add_node(db=db, kind="TestPerson", name="John")
    car = await create_car(db=db, name="volt", person=person)
    await _add_owner_edge(db=db, branch=default_branch, node_id=car.id, owner_id=repository.id)
    branch = await create_branch(db=db, branch_name="branch1")
    await _add_owner_edge(db=db, branch=branch, node_id=car.id, owner_id=branch_owner.id)

    query = HideReplacedBranchAttributeOwnersQuery()
    await query.execute(db=db)

    assert await _deleted_edges(db=db) == []


async def test_default_branch_owner_is_hidden_from_the_first_of_two_branch_owner_writes(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    car_person_schema: SchemaBranch,
) -> None:
    main_owner = await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name="main-owner")
    first_owner = await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name="first-branch-owner")
    second_owner = await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name="second-branch-owner")
    person = await add_node(db=db, kind="TestPerson", name="John")
    car = await create_car(db=db, name="volt", person=person, owner_id=main_owner.id)
    branch = await create_branch(db=db, branch_name="branch1")
    before_first_write = Timestamp()
    await _add_owner_edge(db=db, branch=branch, node_id=car.id, owner_id=first_owner.id)
    between_writes = Timestamp()
    # The second owner write of an earlier release closed the edge of the first write.
    await db.execute_query(
        query=CLOSE_OWNER_EDGE,
        params={"node_id": car.id, "owner_id": first_owner.id, "branch": branch.name, "at": Timestamp().to_string()},
    )
    await _add_owner_edge(db=db, branch=branch, node_id=car.id, owner_id=second_owner.id)
    assert await _active_owner_ids(db=db, branch=branch, node_id=car.id, at=between_writes) == {
        main_owner.id,
        first_owner.id,
    }

    result = await Migration085().execute(migration_input=MigrationInput(db=db))
    deleted_edges = await _deleted_edges(db=db)
    second_result = await Migration085().execute(migration_input=MigrationInput(db=db))

    assert result.errors == []
    assert second_result.errors == []
    assert [(edge["owner_id"], edge["branch"]) for edge in deleted_edges] == [(main_owner.id, branch.name)]
    assert await _deleted_edges(db=db) == deleted_edges
    assert await _active_owner_ids(db=db, branch=branch, node_id=car.id, at=before_first_write) == {main_owner.id}
    assert await _active_owner_ids(db=db, branch=branch, node_id=car.id, at=between_writes) == {first_owner.id}
    assert await _active_owner_ids(db=db, branch=branch, node_id=car.id) == {second_owner.id}
    assert await _active_owner_ids(db=db, branch=default_branch, node_id=car.id) == {main_owner.id}
    branch_car = await NodeManager.get_one(
        db=db, id=car.id, branch=branch, include_metadata=MetadataOptions.OWNER, raise_on_error=True
    )
    assert branch_car.color.owner_id == second_owner.id


async def test_default_branch_owner_added_after_the_branch_start_is_hidden_and_the_merge_keeps_the_branch_owner(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    car_person_schema: SchemaBranch,
) -> None:
    """The merge of the branch gives the owner of the branch alone, as the merge of an earlier release did."""
    main_owner = await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name="main-owner")
    later_owner = await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name="later-main-owner")
    branch_owner = await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name="branch-owner")
    person = await add_node(db=db, kind="TestPerson", name="John")
    car = await create_car(db=db, name="volt", person=person, owner_id=main_owner.id)
    branch = await create_branch(db=db, branch_name="branch1")
    await _add_owner_edge(db=db, branch=branch, node_id=car.id, owner_id=branch_owner.id)
    # An owner change on the default branch after the start of the branch, as an earlier release stored it.
    await db.execute_query(
        query=CLOSE_OWNER_EDGE,
        params={
            "node_id": car.id,
            "owner_id": main_owner.id,
            "branch": default_branch.name,
            "at": Timestamp().to_string(),
        },
    )
    await _add_owner_edge(db=db, branch=default_branch, node_id=car.id, owner_id=later_owner.id)
    assert await _active_owner_ids(db=db, branch=branch, node_id=car.id) == {main_owner.id, branch_owner.id}

    result = await Migration085().execute(migration_input=MigrationInput(db=db))

    assert result.errors == []
    assert sorted((edge["owner_id"], edge["branch"]) for edge in await _deleted_edges(db=db)) == sorted(
        [(main_owner.id, branch.name), (later_owner.id, branch.name)]
    )
    assert await _active_owner_ids(db=db, branch=branch, node_id=car.id) == {branch_owner.id}
    assert await _active_owner_ids(db=db, branch=default_branch, node_id=car.id) == {later_owner.id}

    coordinator = await get_diff_coordinator(db=db, branch=branch)
    await coordinator.update_branch_diff(base_branch=default_branch, diff_branch=branch)
    merger = await get_diff_merger(db=db, branch=branch)
    await merger.merge_graph(at=Timestamp())

    assert await _active_owner_ids(db=db, branch=default_branch, node_id=car.id) == {branch_owner.id}


async def test_merged_branch_gets_no_deleted_edge(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    car_person_schema: SchemaBranch,
) -> None:
    main_owner = await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name="main-owner")
    branch_owner = await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name="branch-owner")
    person = await add_node(db=db, kind="TestPerson", name="John")
    car = await create_car(db=db, name="volt", person=person, owner_id=main_owner.id)
    branch = await create_branch(db=db, branch_name="branch1")
    await _add_owner_edge(db=db, branch=branch, node_id=car.id, owner_id=branch_owner.id)
    branch.status = BranchStatus.MERGED
    await branch.save(db=db)

    result = await Migration085().execute(migration_input=MigrationInput(db=db))

    assert result.errors == []
    assert await _deleted_edges(db=db) == []


@pytest.mark.parametrize(
    ("kind", "extra"),
    [
        pytest.param(InfrahubKind.ACCOUNTGROUP, {}, id="account-group"),
        pytest.param(InfrahubKind.REPOSITORY, {"location": "git@github.com:user/repo01.git"}, id="repository"),
    ],
)
async def test_default_branch_source_that_the_branch_replaced_is_hidden_and_the_merge_keeps_the_branch_source(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    car_person_schema: SchemaBranch,
    kind: str,
    extra: dict[str, str],
) -> None:
    main_source = await add_node(db=db, kind=kind, name="main-source", **extra)
    branch_source = await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name="branch-source")
    person = await add_node(db=db, kind="TestPerson", name="John")
    car = await create_car(db=db, name="volt", person=person)
    await _add_owner_edge(
        db=db, branch=default_branch, node_id=car.id, owner_id=main_source.id, edge_type=SOURCE_EDGE_TYPE
    )
    branch = await create_branch(db=db, branch_name="branch1")
    await _add_owner_edge(db=db, branch=branch, node_id=car.id, owner_id=branch_source.id, edge_type=SOURCE_EDGE_TYPE)
    before_upgrade = Timestamp()
    assert await _active_owner_ids(db=db, branch=branch, node_id=car.id, edge_type=SOURCE_EDGE_TYPE) == {
        main_source.id,
        branch_source.id,
    }

    result = await Migration085().execute(migration_input=MigrationInput(db=db))
    deleted_edges = await _deleted_edges(db=db, edge_type=SOURCE_EDGE_TYPE)
    second_result = await Migration085().execute(migration_input=MigrationInput(db=db))

    assert result.errors == []
    assert second_result.errors == []
    assert [(edge["owner_id"], edge["branch"]) for edge in deleted_edges] == [(main_source.id, branch.name)]
    assert await _deleted_edges(db=db, edge_type=SOURCE_EDGE_TYPE) == deleted_edges
    for at in (None, before_upgrade):
        branch_car = await NodeManager.get_one(
            db=db, id=car.id, branch=branch, at=at, include_metadata=MetadataOptions.SOURCE, raise_on_error=True
        )
        assert branch_car.color.source_id == branch_source.id
    main_car = await NodeManager.get_one(
        db=db, id=car.id, branch=default_branch, include_metadata=MetadataOptions.SOURCE, raise_on_error=True
    )
    assert main_car.color.source_id == main_source.id

    coordinator = await get_diff_coordinator(db=db, branch=branch)
    await coordinator.update_branch_diff(base_branch=default_branch, diff_branch=branch)
    merger = await get_diff_merger(db=db, branch=branch)
    await merger.merge_graph(at=Timestamp())

    assert await _active_owner_ids(db=db, branch=default_branch, node_id=car.id, edge_type=SOURCE_EDGE_TYPE) == {
        branch_source.id
    }


async def test_default_branch_owner_and_source_of_a_branch_local_attribute_hide_the_global_ones(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
) -> None:
    """The create of a repository writes the edges of its branch-local `commit` on the global branch."""
    first = await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name="dc-emea")
    second = await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name="security")
    repository = await add_node(
        db=db,
        kind=InfrahubKind.REPOSITORY,
        name="repo01",
        location="git@github.com:user/repo01.git",
        commit={"value": "abc", "owner": first.id, "source": first.id},
    )
    for edge_type in ("HAS_OWNER", SOURCE_EDGE_TYPE):
        await db.execute_query(
            query=ADD_COMMIT_EDGE % {"edge_type": edge_type},
            params={
                "node_id": repository.id,
                "peer_id": second.id,
                "branch": default_branch.name,
                "at": Timestamp().to_string(),
            },
        )
    holders = [
        HolderKey(vertex=HolderVertex.ATTRIBUTE, attribute="commit"),
        HolderKey(vertex=HolderVertex.ATTRIBUTE, holds=HolderList.SOURCES, attribute="commit"),
    ]
    for holder in holders:
        owners = await read_owners(db=db, branch=default_branch, node_id=repository.id, holder=holder)
        assert set(owners or ()) == {first.id, second.id}

    result = await Migration085().execute(migration_input=MigrationInput(db=db))
    hidden = [await _deleted_edges(db=db, edge_type=edge_type) for edge_type in ("HAS_OWNER", SOURCE_EDGE_TYPE)]
    second_result = await Migration085().execute(migration_input=MigrationInput(db=db))

    assert (result.errors, second_result.errors) == ([], [])
    for holder in holders:
        assert await read_owners(db=db, branch=default_branch, node_id=repository.id, holder=holder) == (second.id,)
    assert [[(edge["owner_id"], edge["branch"]) for edge in edges] for edges in hidden] == [
        [(first.id, default_branch.name)]
    ] * 2
    assert [await _deleted_edges(db=db, edge_type=edge_type) for edge_type in ("HAS_OWNER", SOURCE_EDGE_TYPE)] == hidden
    read = await NodeManager.get_one(
        db=db, id=repository.id, include_metadata=MetadataOptions.LINKED_NODES, raise_on_error=True
    )
    assert (read.commit.owner_id, read.commit.source_id) == (second.id, second.id)


async def test_branch_attribute_stays_from_its_profile_when_the_default_branch_profile_is_newer(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    car_person_schema: SchemaBranch,
) -> None:
    main_profile = await add_node(db=db, kind="ProfileTestCar", profile_name="main-profile")
    branch_profile = await add_node(db=db, kind="ProfileTestCar", profile_name="branch-profile")
    person = await add_node(db=db, kind="TestPerson", name="John")
    car = await create_car(db=db, name="volt", person=person)
    branch = await create_branch(db=db, branch_name="branch1")
    await _add_owner_edge(db=db, branch=branch, node_id=car.id, owner_id=branch_profile.id, edge_type=SOURCE_EDGE_TYPE)
    await _add_owner_edge(
        db=db, branch=default_branch, node_id=car.id, owner_id=main_profile.id, edge_type=SOURCE_EDGE_TYPE
    )

    result = await Migration085().execute(migration_input=MigrationInput(db=db))

    assert result.errors == []
    branch_car = await NodeManager.get_one(
        db=db, id=car.id, branch=branch, include_metadata=MetadataOptions.SOURCE, raise_on_error=True
    )
    assert branch_car.color.source_id == branch_profile.id
    assert branch_car.color.is_from_profile is True
