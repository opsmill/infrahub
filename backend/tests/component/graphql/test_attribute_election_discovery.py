from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING

import pytest

from infrahub.core.constants import GLOBAL_BRANCH_NAME
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.migrations.graph.m020_duplicate_edges import (
    DeleteDuplicateHasValueEdgesQuery,
    DeleteDuplicateIsProtectedEdgesQuery,
)
from infrahub.core.migrations.graph.m052_fix_global_branch_level import FixGlobalBranchLevelQuery
from infrahub.core.node import Node
from infrahub.core.query import QueryType
from infrahub.core.query.node import NodeListGetAttributeQuery
from tests.component.graphql.attribute_election_discovery import Election, read_rows

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

RAW_NODE = "election-discovery"
ORIGINAL = "2025-01-01T00:00:00.000000Z"
BEFORE_CHANGE = "2025-01-02T00:00:00.000000Z"
CHANGE = "2025-01-03T00:00:00.000000Z"
AFTER_CHANGE = "2025-01-04T00:00:00.000000Z"
INHERITED = (RAW_NODE, "label", "inherited", False, False, None)


@pytest.fixture
async def raw_attribute(db: InfrahubDatabase, default_branch: Branch) -> None:
    await db.execute_query(
        query="""
CREATE (:Node {uuid: $id})-[:HAS_ATTRIBUTE $edge]->(a:Attribute {name: 'label'}),
       (a)-[:HAS_VALUE $edge]->(:AttributeValue {value: 'inherited', is_default: false}),
       (a)-[:IS_PROTECTED $edge]->(:Boolean {value: false})
        """,
        params={
            "id": RAW_NODE,
            "edge": {
                "branch": default_branch.name,
                "branch_level": default_branch.hierarchy_level,
                "from": ORIGINAL,
                "status": "active",
            },
        },
        type=QueryType.WRITE,
    )


async def test_uuid_read_only_returns_attributes_from_vertex_visible_at_read_time(
    db: InfrahubDatabase, default_branch: Branch, raw_attribute: None
) -> None:
    await db.execute_query(
        query="""
MATCH (current:Node {uuid: $id})-[r:HAS_ATTRIBUTE]->(a)-[v:HAS_VALUE]->()
MATCH (a)-[p:IS_PROTECTED]->(protected)
CREATE (:Node:TestPreviousKind {uuid: $id})-[old_attr:HAS_ATTRIBUTE]->(old:Attribute {name: a.name}),
       (old)-[old_value:HAS_VALUE]->(:AttributeValue {value: 'previous', is_default: false}),
       (old)-[old_protection:IS_PROTECTED]->(protected)
SET current:TestCurrentKind,
    old_attr = properties(r), old_attr.to = $change, r.from = $change,
    old_value = properties(v), old_protection = properties(p)
        """,
        params={"id": RAW_NODE, "change": CHANGE},
        type=QueryType.WRITE,
    )
    previous = (RAW_NODE, "label", "previous", False, False, None)
    for at, expected_row in [(BEFORE_CHANGE, previous), (AFTER_CHANGE, INHERITED)]:
        query = await NodeListGetAttributeQuery.init(db=db, ids=[RAW_NODE], branch=default_branch, at=at)
        assert await read_rows(db, query) == Counter({expected_row: 1})


@pytest.mark.parametrize(
    ("selector", "mutation"),
    [
        (Election.ATTRIBUTE, "CREATE (n)-[:HAS_ATTRIBUTE $tombstone]->(a)"),
        (Election.VALUE, "CREATE (a)-[:HAS_VALUE $tombstone]->(v)"),
    ],
    ids=["attribute", "value"],
)
async def test_winning_tombstone_masks_inherited_row(
    db: InfrahubDatabase, default_branch: Branch, raw_attribute: None, selector: Election, mutation: str
) -> None:
    branch = await create_branch(db=db, branch_name="deletion", at=BEFORE_CHANGE)
    await db.execute_query(
        query=f"""
MATCH (n:Node {{uuid: $id}})-[:HAS_ATTRIBUTE]->(a)-[:HAS_VALUE]->(v)
{mutation}
        """,
        params={
            "id": RAW_NODE,
            "tombstone": {
                "branch": branch.name,
                "branch_level": branch.hierarchy_level,
                "from": CHANGE,
                "status": "deleted",
            },
        },
        type=QueryType.WRITE,
    )
    historical = await NodeListGetAttributeQuery.init(db=db, ids=[RAW_NODE], branch=branch, at=BEFORE_CHANGE)
    assert await read_rows(db, historical) == Counter({INHERITED: 1})
    assert await read_rows(db, historical, selector) == Counter({INHERITED: 1})
    main = await NodeListGetAttributeQuery.init(db=db, ids=[RAW_NODE], branch=default_branch, at=AFTER_CHANGE)
    assert await read_rows(db, main) == Counter({INHERITED: 1})
    assert await read_rows(db, main, selector) == Counter({INHERITED: 1})
    for read_branch, agnostic in [(branch, False), (default_branch, True)]:
        query = await NodeListGetAttributeQuery.init(
            db=db, ids=[RAW_NODE], branch=read_branch, at=AFTER_CHANGE, branch_agnostic=agnostic
        )
        assert await read_rows(db, query) == Counter()
        assert await read_rows(db, query, selector) == Counter({INHERITED: 1})


async def test_equal_rank_values_have_no_stable_winner(
    db: InfrahubDatabase, default_branch: Branch, raw_attribute: None
) -> None:
    await db.execute_query(
        query="""
MATCH (:Node {uuid: $id})-[:HAS_ATTRIBUTE]->(a)-[r:HAS_VALUE]->()
CREATE (a)-[tied:HAS_VALUE]->(:AttributeValue {value: 'tied', is_default: true})
SET tied = properties(r)
        """,
        params={"id": RAW_NODE},
        type=QueryType.WRITE,
    )
    tied = (RAW_NODE, "label", "tied", True, False, None)
    query = await NodeListGetAttributeQuery.init(db=db, ids=[RAW_NODE], branch=default_branch, at=AFTER_CHANGE)
    assert await read_rows(db, query) in (Counter({INHERITED: 1}), Counter({tied: 1}))
    assert await read_rows(db, query, Election.VALUE) == Counter({INHERITED: 1, tied: 1})


async def test_profile_source_status_breaks_equal_branch_and_time_rank(
    db: InfrahubDatabase, default_branch: Branch, raw_attribute: None
) -> None:
    await db.execute_query(
        query="""
MATCH (:Node {uuid: $id})-[:HAS_ATTRIBUTE]->(a)-[r:HAS_VALUE]->()
CREATE (a)-[active:HAS_SOURCE]->(profile:Node:CoreProfile),
       (a)-[deleted:HAS_SOURCE]->(profile)
SET active = properties(r), deleted = properties(r), deleted.status = 'deleted'
        """,
        params={"id": RAW_NODE},
        type=QueryType.WRITE,
    )
    query = await NodeListGetAttributeQuery.init(db=db, ids=[RAW_NODE], branch=default_branch, at=AFTER_CHANGE)
    assert await read_rows(db, query) == Counter({(RAW_NODE, "label", "inherited", False, False, True): 1})
    assert await read_rows(db, query, Election.PROFILE) == Counter(
        {
            (RAW_NODE, "label", "inherited", False, False, True): 1,
            (RAW_NODE, "label", "inherited", False, False, False): 1,
        }
    )


async def test_migration_020_removes_identical_value_and_protection_edges(
    db: InfrahubDatabase, default_branch: Branch, raw_attribute: None
) -> None:
    await db.execute_query(
        query="""
MATCH (:Node {uuid: $id})-[:HAS_ATTRIBUTE]->(a)-[r:HAS_VALUE]->(v)
MATCH (a)-[p:IS_PROTECTED]->(b)
CREATE (a)-[value_copy:HAS_VALUE]->(v), (a)-[protection_copy:IS_PROTECTED]->(b)
SET value_copy = properties(r), protection_copy = properties(p)
        """,
        params={"id": RAW_NODE},
        type=QueryType.WRITE,
    )
    query = await NodeListGetAttributeQuery.init(db=db, ids=[RAW_NODE], branch=default_branch, at=AFTER_CHANGE)
    assert await read_rows(db, query) == Counter({INHERITED: 1})
    for selector in (Election.VALUE, Election.PROTECTION):
        assert await read_rows(db, query, selector) == Counter({INHERITED: 2})

    for repair in (DeleteDuplicateHasValueEdgesQuery, DeleteDuplicateIsProtectedEdgesQuery):
        await (await repair.init(db=db)).execute(db=db)

    assert await read_rows(db, query) == Counter({INHERITED: 1})
    for selector in (Election.VALUE, Election.PROTECTION):
        assert await read_rows(db, query, selector) == Counter({INHERITED: 1})


async def test_migration_052_repairs_global_rank_but_not_candidate_cardinality(
    db: InfrahubDatabase, default_branch: Branch, raw_attribute: None
) -> None:
    branch = await create_branch(db=db, branch_name="global-rank", at=BEFORE_CHANGE)
    await db.execute_query(
        query="""
MATCH (:Node {uuid: $id})-[:HAS_ATTRIBUTE]->(a)-[r:HAS_VALUE]->()
CREATE (a)-[global_value:HAS_VALUE]->(:AttributeValue {value: 'global', is_default: true})
SET global_value = properties(r),
    global_value.branch = $global, global_value.branch_level = $bad_level, r.from = $change
        """,
        params={
            "id": RAW_NODE,
            "global": GLOBAL_BRANCH_NAME,
            "bad_level": branch.hierarchy_level,
            "change": CHANGE,
        },
        type=QueryType.WRITE,
    )
    query = await NodeListGetAttributeQuery.init(db=db, ids=[RAW_NODE], branch=default_branch, at=AFTER_CHANGE)
    global_row = (RAW_NODE, "label", "global", True, False, None)
    assert await read_rows(db, query) == Counter({global_row: 1})
    assert await read_rows(db, query, Election.VALUE) == Counter({global_row: 1, INHERITED: 1})

    await (await FixGlobalBranchLevelQuery.init(db=db)).execute(db=db)

    assert await read_rows(db, query) == Counter({INHERITED: 1})
    assert await read_rows(db, query, Election.VALUE) == Counter({global_row: 1, INHERITED: 1})


async def test_global_attribute_keeps_implicit_snapshot_after_new_write(
    db: InfrahubDatabase, default_branch: Branch, car_person_schema_global: None
) -> None:
    person = await Node.init(db=db, schema="TestPerson", branch=default_branch)
    await person.new(db=db, name="Snapshot", height=170)
    await person.save(db=db)
    read_scope = {"ids": [person.get_id()], "fields": {"height": True}, "branch": default_branch}
    snapshot = await NodeListGetAttributeQuery.init(db=db, **read_scope)

    write_at = snapshot.at.add(seconds=1)
    person.height.value = 180
    await person.save(db=db, at=write_at)

    historical = await NodeListGetAttributeQuery.init(db=db, at=snapshot.at, branch_agnostic=True, **read_scope)
    later = await NodeListGetAttributeQuery.init(db=db, at=write_at.add(seconds=1), **read_scope)
    for query, height in [(snapshot, 170), (historical, 170), (later, 180)]:
        expected = Counter({(person.get_id(), "height", height, False, False, None): 1})
        assert await read_rows(db, query) == expected
        for selector in Election:
            assert await read_rows(db, query, selector) == expected


async def test_branch_value_override_exposes_inherited_value_without_election(
    db: InfrahubDatabase, default_branch: Branch, car_person_schema: SchemaBranch
) -> None:
    person = await Node.init(db=db, schema="TestPerson", branch=default_branch)
    await person.new(db=db, name="Override", height=170)
    await person.save(db=db)
    branch = await create_branch(db=db, branch_name="override")
    override = await NodeManager.get_one(db=db, id=person.get_id(), branch=branch)
    assert override is not None
    override.height.value = 180
    await override.save(db=db)

    query = await NodeListGetAttributeQuery.init(db=db, ids=[person.get_id()], fields={"height": True}, branch=branch)
    old = (person.get_id(), "height", 170, False, False, None)
    new = (person.get_id(), "height", 180, False, False, None)
    assert await read_rows(db, query) == Counter({new: 1})
    assert await read_rows(db, query, Election.VALUE) == Counter({old: 1, new: 1})
