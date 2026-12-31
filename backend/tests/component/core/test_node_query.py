from dataclasses import dataclass

import pytest

from infrahub.core.branch import Branch
from infrahub.core.constants import (
    SYSTEM_USER_ID,
    InfrahubKind,
    MetadataOptions,
    PoolRecordProvenance,
    RelationshipDirection,
    RelationshipHierarchyDirection,
    SchemaPathType,
)
from infrahub.core.manager import NodeManager
from infrahub.core.migrations.schema.node_attribute_remove import (
    NodeAttributeRemoveMigration,
    NodeAttributeRemoveMigrationQuery01,
)
from infrahub.core.migrations.schema.node_kind_update import (
    NodeKindUpdateMigration,
    NodeKindUpdateMigrationQuery01,
)
from infrahub.core.node import Node
from infrahub.core.node.resource_manager.number_pool import CoreNumberPool
from infrahub.core.path import SchemaPath
from infrahub.core.query.node import (
    NodeCreateAllQuery,
    NodeDeleteQuery,
    NodeGetHierarchyQuery,
    NodeListGetAttributeQuery,
    NodeListGetInfoQuery,
    NodeListGetRelationshipsQuery,
)
from infrahub.core.query.resource_manager import TrackingPool
from infrahub.core.registry import registry
from infrahub.core.schema import NodeSchema, SchemaRoot
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.timestamp import Timestamp
from infrahub.core.utils import count_nodes, get_nodes
from infrahub.database import InfrahubDatabase
from tests.helpers.number_pool import add_pool_range
from tests.helpers.query_plan import explain_plan_operators
from tests.helpers.schema import TICKET, load_schema


async def test_query_NodeCreateAllQuery(
    db: InfrahubDatabase, default_branch: Branch, car_person_schema: SchemaBranch, first_account: Node
) -> None:
    obj = await Node.init(db=db, schema="TestPerson", branch=default_branch)
    await obj.new(db=db, name="John", height=180)
    await obj.save(db=db)

    car = await Node.init(db=db, schema="TestCar", branch=default_branch)
    await car.new(
        db=db,
        _owner=first_account,
        name="camry",
        nbr_seats=5,
        is_electric=False,
        owner={"id": obj.id, "_relation__source": first_account},
    )

    query = await NodeCreateAllQuery.init(db=db, node=car, user_id="abcd")
    await query.execute(db=db)

    assert all(query.get_self_ids())


async def test_query_NodeCreateAllQuery_of_a_node_without_a_number_pool_plans_no_pool_step(
    db: InfrahubDatabase, default_branch: Branch, car_person_schema: SchemaBranch
) -> None:
    person = await Node.init(db=db, schema="TestPerson", branch=default_branch)
    await person.new(db=db, name="John", height=180)

    query = await NodeCreateAllQuery.init(db=db, node=person, user_id="abcd")
    operators = await explain_plan_operators(db=db, query=query)

    assert [operator for operator in operators if "pool" in operator.lower()] == []


async def test_query_NodeCreateAllQuery_iphost(
    db: InfrahubDatabase, default_branch: Branch, all_attribute_types_schema: NodeSchema
) -> None:
    obj = await Node.init(db=db, schema="TestAllAttributeTypes", branch=default_branch)
    await obj.new(db=db, ipaddress="10.2.5.2/24")

    query = await NodeCreateAllQuery.init(db=db, node=obj, user_id="abcd")
    await query.execute(db=db)

    nodes = await get_nodes(db=db, label="AttributeIPHost")
    assert len(nodes) == 1
    attribute = nodes[0]

    assert attribute["value"] == "10.2.5.2/24"
    assert attribute["version"] == 4
    assert attribute["binary_address"] == "00001010000000100000010100000010"
    assert attribute["prefixlen"] == 24

    assert await count_nodes(db=db, label="AttributeIPNetwork") == 0


async def test_query_NodeCreateAllQuery_ipaddress(
    db: InfrahubDatabase, default_branch: Branch, all_attribute_types_schema: NodeSchema
) -> None:
    """A bare IPAddress value shares the AttributeIPHost vertex shape, without any prefix in its value."""
    obj = await Node.init(db=db, schema="TestAllAttributeTypes", branch=default_branch)
    await obj.new(db=db, bare_address="10.2.5.2")

    query = await NodeCreateAllQuery.init(db=db, node=obj, user_id="abcd")
    await query.execute(db=db)

    nodes = await get_nodes(db=db, label="AttributeIPHost")
    assert len(nodes) == 1
    attribute = nodes[0]

    assert attribute["value"] == "10.2.5.2"
    assert attribute["version"] == 4
    assert attribute["binary_address"] == "00001010000000100000010100000010"
    assert attribute["prefixlen"] == 32

    assert await count_nodes(db=db, label="AttributeIPNetwork") == 0


async def test_query_NodeCreateAllQuery_ipnetwork(
    db: InfrahubDatabase, default_branch: Branch, all_attribute_types_schema: NodeSchema
) -> None:
    obj = await Node.init(db=db, schema="TestAllAttributeTypes", branch=default_branch)
    await obj.new(db=db, prefix="10.2.5.0/24")

    query = await NodeCreateAllQuery.init(db=db, node=obj, user_id="abcd")
    await query.execute(db=db)

    nodes = await get_nodes(db=db, label="AttributeIPNetwork")
    assert len(nodes) == 1
    prefix = nodes[0]

    assert prefix["value"] == "10.2.5.0/24"
    assert prefix["version"] == 4
    assert prefix["binary_address"] == "00001010000000100000010100000000"
    assert prefix["prefixlen"] == 24
    # assert prefix["num_addresses"] == 256

    assert await count_nodes(db=db, label="AttributeIPHost") == 0


async def test_query_NodeListGetInfoQuery(
    db: InfrahubDatabase,
    person_john_main: Node,
    person_jim_main: Node,
    person_albert_main: Node,
    person_alfred_main: Node,
    branch: Branch,
) -> None:
    right_now = Timestamp()
    ids = [person_john_main.id, person_jim_main.id, person_albert_main.id]
    query = await NodeListGetInfoQuery.init(db=db, branch=branch, ids=ids)
    await query.execute(db=db)
    assert len(query.results) == 3
    assert {r.get("node_uuid") for r in query.results} == {
        person_john_main.id,
        person_jim_main.id,
        person_albert_main.id,
    }

    query_with_metadata = await NodeListGetInfoQuery.init(
        db=db, branch=branch, ids=ids, include_metadata=MetadataOptions.USER_TIMESTAMPS
    )
    await query_with_metadata.execute(db=db)
    async for node in query_with_metadata.get_nodes(db=db, duplicate=False):
        assert node.node_uuid in ids
        assert node.created_at < right_now
        assert node.created_by == SYSTEM_USER_ID
        assert node.updated_at == node.created_at
        assert node.updated_by == SYSTEM_USER_ID

    query_with_metadata = await NodeListGetInfoQuery.init(
        db=db, branch=branch, branch_agnostic=True, ids=ids, include_metadata=MetadataOptions.USER_TIMESTAMPS
    )
    await query_with_metadata.execute(db=db)
    async for node in query_with_metadata.get_nodes(db=db, duplicate=False):
        assert node.node_uuid in ids
        assert node.created_at < right_now
        assert node.created_by == SYSTEM_USER_ID
        assert node.updated_at == node.created_at
        assert node.updated_by == SYSTEM_USER_ID


async def test_query_NodeListGetInfoQuery_renamed(
    db: InfrahubDatabase,
    person_john_main: Node,
    person_jim_main: Node,
    person_albert_main: Node,
    person_alfred_main: Node,
    branch: Branch,
) -> None:
    schema = registry.schema.get_schema_branch(name=branch.name)
    candidate_schema = schema.duplicate()
    person_schema = candidate_schema.get(name="TestPerson")
    candidate_schema.delete(name="TestPerson")
    person_schema.name = "NewPerson"
    person_schema.namespace = "Test2"
    candidate_schema.set(name="Test2NewPerson", schema=person_schema)
    assert person_schema.kind == "Test2NewPerson"

    migration = NodeKindUpdateMigration(
        previous_node_schema=schema.get(name="TestPerson"),
        new_node_schema=person_schema,
        schema_path=SchemaPath(
            path_type=SchemaPathType.ATTRIBUTE, schema_kind="Test2NewPerson", field_name="namespace"
        ),
    )
    query = await NodeKindUpdateMigrationQuery01.init(db=db, branch=branch, migration=migration)
    await query.execute(db=db)

    ids = [person_john_main.id, person_jim_main.id, person_albert_main.id]
    query = await NodeListGetInfoQuery.init(db=db, branch=branch, ids=ids)
    await query.execute(db=db)
    results = [node.labels async for node in query.get_nodes(db=db)]
    for result in results:
        assert sorted(result) == ["CoreNode", "Node", "Test2NewPerson"]


async def test_query_NodeListGetAttributeQuery_all_fields(db: InfrahubDatabase, base_dataset_02: dict) -> None:
    default_branch = await registry.get_branch(db=db, branch="main")
    branch1 = await registry.get_branch(db=db, branch="branch1")

    # Query all the nodes in main but only c1 and c2 present
    # Expect 4 attributes per node(x2) = 8 attributes
    query = await NodeListGetAttributeQuery.init(db=db, ids=["c1", "c2", "c3"], branch=default_branch)
    await query.execute(db=db)
    assert sorted(query.get_attributes_group_by_node().keys()) == ["c1", "c2"]
    assert len(list(query.get_results())) == 8
    assert len(query.get_attributes_group_by_node()["c1"].attrs) == 4
    assert len(query.get_attributes_group_by_node()["c2"].attrs) == 4

    # Query all the nodes in branch1, only c1 and c3 present
    query = await NodeListGetAttributeQuery.init(db=db, ids=["c1", "c2", "c3"], branch=branch1)
    await query.execute(db=db)
    assert sorted(query.get_attributes_group_by_node().keys()) == ["c1", "c3"]
    assert len(list(query.get_results())) == 8
    assert len(query.get_attributes_group_by_node()["c1"].attrs) == 4
    assert len(query.get_attributes_group_by_node()["c3"].attrs) == 4


async def test_query_NodeListGetAttributeQuery_with_source(
    db: InfrahubDatabase,
    default_branch: Branch,
    criticality_schema: NodeSchema,
    first_account: Node,
    second_account: Node,
) -> None:
    obj1 = await Node.init(db=db, schema=criticality_schema)
    await obj1.new(db=db, name="low", level=4, _source=first_account)
    await obj1.save(db=db)

    obj2 = await Node.init(db=db, schema=criticality_schema)
    await obj2.new(
        db=db,
        name="medium",
        level={"value": 3, "source": second_account.id},
        description="My desc",
        color="#333333",
        _source=first_account,
    )
    await obj2.save(db=db)

    default_branch = await registry.get_branch(db=db, branch="main")

    query = await NodeListGetAttributeQuery.init(
        db=db, ids=[obj1.id, obj2.id], branch=default_branch, include_metadata=MetadataOptions.SOURCE
    )
    await query.execute(db=db)
    assert sorted(query.get_attributes_group_by_node().keys()) == sorted([obj1.id, obj2.id])
    assert (
        query.get_attributes_group_by_node()[obj1.id].attrs["name"].node_properties["source"].uuid == first_account.id
    )
    assert (
        query.get_attributes_group_by_node()[obj2.id].attrs["level"].node_properties["source"].uuid == second_account.id
    )
    assert (
        query.get_attributes_group_by_node()[obj2.id].attrs["name"].node_properties["source"].uuid == first_account.id
    )


async def test_query_NodeListGetAttributeQuery(db: InfrahubDatabase, base_dataset_02: dict) -> None:
    default_branch = await registry.get_branch(db=db, branch="main")
    branch1 = await registry.get_branch(db=db, branch="branch1")

    # Query all the nodes in main but only c1 and c2 present
    # Expect 2 attributes per node(x2) = 4 attributes
    query = await NodeListGetAttributeQuery.init(
        db=db, ids=["c1", "c2", "c3"], branch=default_branch, fields={"name": True, "is_electric": True}
    )
    await query.execute(db=db)
    assert sorted(query.get_attributes_group_by_node().keys()) == ["c1", "c2"]
    assert len(query.get_attributes_group_by_node()["c1"].attrs) == 2
    assert len(query.get_attributes_group_by_node()["c2"].attrs) == 2
    assert len(list(query.get_results())) == 4

    # Query all the nodes in branch1: c1 and c3 present
    query = await NodeListGetAttributeQuery.init(
        db=db, ids=["c1", "c2", "c3"], branch=branch1, fields={"nbr_seats": True}
    )
    await query.execute(db=db)
    assert sorted(query.get_attributes_group_by_node().keys()) == ["c1", "c3"]
    assert len(query.get_attributes_group_by_node()["c1"].attrs) == 1
    assert len(query.get_attributes_group_by_node()["c3"].attrs) == 1
    assert len(list(query.get_results())) == 2

    # Query c1 in branch1
    query = await NodeListGetAttributeQuery.init(db=db, ids=["c1"], branch=branch1, fields={"nbr_seats": True})
    await query.execute(db=db)
    assert sorted(query.get_attributes_group_by_node().keys()) == ["c1"]
    assert len(list(query.get_results())) == 1

    # Query all the nodes in branch1, only c1 and c3 present
    query = await NodeListGetAttributeQuery.init(
        db=db, ids=["c1", "c2", "c3"], branch=branch1, fields={"nbr_seats": True}
    )
    await query.execute(db=db)
    assert sorted(query.get_attributes_group_by_node().keys()) == ["c1", "c3"]
    assert len(list(query.get_results())) == 2


async def test_query_NodeListGetAttributeQuery_branch_agnostic(
    db: InfrahubDatabase,
    default_branch: Branch,
    person_john_main: Node,
    person_jim_main: Node,
) -> None:
    right_now = Timestamp()
    ids = [person_john_main.id, person_jim_main.id]

    # Test without metadata first
    query = await NodeListGetAttributeQuery.init(db=db, ids=ids, branch=default_branch, branch_agnostic=True)
    await query.execute(db=db)
    assert sorted(query.get_attributes_group_by_node().keys()) == sorted(ids)

    # Test with updated metadata
    query_with_metadata = await NodeListGetAttributeQuery.init(
        db=db,
        ids=ids,
        branch=default_branch,
        branch_agnostic=True,
        include_metadata=MetadataOptions.UPDATED_AT | MetadataOptions.UPDATED_BY,
    )
    await query_with_metadata.execute(db=db)
    attrs_by_node = query_with_metadata.get_attributes_group_by_node()
    for node_id in ids:
        assert node_id in attrs_by_node
        for attr in attrs_by_node[node_id].attrs.values():
            assert attr.updated_at is not None
            assert attr.updated_at < right_now
            assert attr.updated_by == SYSTEM_USER_ID


async def test_query_NodeListGetAttributeQuery_deleted(db: InfrahubDatabase, base_dataset_02: dict) -> None:
    default_branch = await registry.get_branch(db=db, branch="main")
    branch1 = await registry.get_branch(db=db, branch="branch1")

    schema = registry.schema.get_schema_branch(name=branch1.name)
    car_schema = schema.get(name="TestCar")

    migration = NodeAttributeRemoveMigration(
        previous_node_schema=car_schema,
        new_node_schema=car_schema,
        schema_path=SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind="TestCar", field_name="is_electric"),
    )
    query = await NodeAttributeRemoveMigrationQuery01.init(db=db, branch=branch1, migration=migration)
    await query.execute(db=db)

    # Query all the nodes in main but only c1 and c2 present
    # Expect 2 attributes per node(x2) = 4 attributes
    query = await NodeListGetAttributeQuery.init(
        db=db,
        ids=["c1", "c2", "c3"],
        branch=default_branch,
    )
    await query.execute(db=db)
    assert sorted(query.get_attributes_group_by_node().keys()) == ["c1", "c2"]

    assert len(query.get_attributes_group_by_node()["c1"].attrs) == 4

    # Query all the nodes in branch1: c1 and c3 present
    # Expect 6 attributes because each node has 1 but c1at2 has its value and its protected flag defined both in Main and Branch1
    query = await NodeListGetAttributeQuery.init(db=db, ids=["c1", "c2", "c3"], branch=branch1)
    await query.execute(db=db)
    assert sorted(query.get_attributes_group_by_node().keys()) == ["c1", "c3"]
    assert len(query.get_attributes_group_by_node()["c1"].attrs) == 3
    assert len(query.get_attributes_group_by_node()["c3"].attrs) == 3

    # Query c1 in branch1
    # Expect 4 attributes because c1at2 has its value and its protected flag defined both in Main and Branch1
    query = await NodeListGetAttributeQuery.init(
        db=db, ids=["c1"], branch=branch1, fields={"nbr_seats": True, "is_electric": True}
    )
    await query.execute(db=db)
    assert sorted(query.get_attributes_group_by_node().keys()) == ["c1"]
    assert len(query.get_attributes_group_by_node()["c1"].attrs) == 1


DUPLICATE_IDS = {
    "duplicate-sorts-first": "00000000-0000-0000-0000-000000000000",
    "duplicate-sorts-last": "ffffffff-ffff-ffff-ffff-ffffffffffff",
}


async def _duplicate_name_attribute(*, db: InfrahubDatabase, node_id: str, duplicate_id: str) -> str:
    """Give the node a second `name` attribute, a copy of the first with another id, and return the id of the first."""
    records = await db.execute_query(
        query="""
            MATCH (n:Node {uuid: $uuid})-[ha:HAS_ATTRIBUTE]->(a:Attribute {name: "name"})
            MATCH (a)-[hv:HAS_VALUE]->(av:AttributeValue)
            MATCH (a)-[hp:IS_PROTECTED]->(protected:Boolean)
            WHERE ha.status = "active" AND ha.to IS NULL
                AND hv.status = "active" AND hv.to IS NULL
                AND hp.status = "active" AND hp.to IS NULL
            CREATE (n)-[duplicate_ha:HAS_ATTRIBUTE]->(duplicate:Attribute {
                uuid: $duplicate_id, name: a.name, branch_support: a.branch_support
            })
            SET duplicate_ha = properties(ha)
            CREATE (duplicate)-[duplicate_hv:HAS_VALUE]->(av)
            SET duplicate_hv = properties(hv)
            CREATE (duplicate)-[duplicate_hp:IS_PROTECTED]->(protected)
            SET duplicate_hp = properties(hp)
            RETURN a.uuid AS original_id
            """,
        params={"uuid": node_id, "duplicate_id": duplicate_id},
    )
    return records[0]["original_id"]


@pytest.mark.parametrize("duplicate_id", [pytest.param(value, id=name) for name, value in DUPLICATE_IDS.items()])
async def test_query_NodeListGetAttributeQuery_duplicate_attributes_read_as_the_lowest_id(
    db: InfrahubDatabase, default_branch: Branch, criticality_schema: NodeSchema, duplicate_id: str
) -> None:
    """Two attributes with the same name, branch and time read as one attribute, whatever the order of the rows."""
    node = await Node.init(db=db, schema=criticality_schema, branch=default_branch)
    await node.new(db=db, name="duplicated", level=4)
    await node.save(db=db)
    original_id = await _duplicate_name_attribute(db=db, node_id=node.id, duplicate_id=duplicate_id)

    query = await NodeListGetAttributeQuery.init(db=db, ids=[node.id], branch=default_branch)
    await query.execute(db=db)

    attributes = query.get_attributes_group_by_node()[node.id].attrs
    assert attributes["name"].attr_uuid == min(original_id, duplicate_id)


async def test_query_NodeListGetRelationshipsQuery(
    db: InfrahubDatabase, default_branch: Branch, person_jack_tags_main: Node, tag_blue_main: Node, tag_red_main: Node
) -> None:
    default_branch = await registry.get_branch(db=db, branch="main")
    query = await NodeListGetRelationshipsQuery.init(
        db=db,
        ids=[person_jack_tags_main.id],
        branch=default_branch,
    )
    await query.execute(db=db)
    grouped_peer_nodes = query.get_peers_group_by_node()
    assert grouped_peer_nodes.has_node(person_jack_tags_main.id)
    peer_ids = grouped_peer_nodes.get_peer_ids(
        node_id=person_jack_tags_main.id, rel_name="builtintag__testperson", direction=RelationshipDirection.INBOUND
    )
    assert peer_ids == {tag_blue_main.id, tag_red_main.id}


async def test_query_NodeListGetRelationshipsQuery_branch_agnostic(
    db: InfrahubDatabase, default_branch: Branch, person_jack_tags_main: Node, tag_blue_main: Node, tag_red_main: Node
) -> None:
    right_now = Timestamp()

    # Test without metadata first
    query = await NodeListGetRelationshipsQuery.init(
        db=db,
        ids=[person_jack_tags_main.id],
        branch=default_branch,
        branch_agnostic=True,
    )
    await query.execute(db=db)
    grouped_peer_nodes = query.get_peers_group_by_node()
    assert grouped_peer_nodes.has_node(person_jack_tags_main.id)
    peer_ids = grouped_peer_nodes.get_peer_ids(
        node_id=person_jack_tags_main.id, rel_name="builtintag__testperson", direction=RelationshipDirection.INBOUND
    )
    assert peer_ids == {tag_blue_main.id, tag_red_main.id}

    # Test with updated metadata
    query_with_metadata = await NodeListGetRelationshipsQuery.init(
        db=db,
        ids=[person_jack_tags_main.id],
        branch=default_branch,
        branch_agnostic=True,
        include_metadata=MetadataOptions.UPDATED_AT | MetadataOptions.UPDATED_BY,
    )
    await query_with_metadata.execute(db=db)
    grouped_peer_nodes = query_with_metadata.get_peers_group_by_node()
    assert grouped_peer_nodes.has_node(person_jack_tags_main.id)
    for tag in [tag_blue_main, tag_red_main]:
        metadata_map = grouped_peer_nodes.get_metadata_map(
            node_id=person_jack_tags_main.id,
            rel_name="builtintag__testperson",
            direction=RelationshipDirection.INBOUND,
            peer_id=tag.id,
        )
        assert MetadataOptions.UPDATED_AT in metadata_map
        assert metadata_map[MetadataOptions.UPDATED_AT] < right_now
        assert MetadataOptions.UPDATED_BY in metadata_map
        assert metadata_map[MetadataOptions.UPDATED_BY] == SYSTEM_USER_ID


async def test_query_NodeListGetRelationshipsQuery_hierarchical(
    db: InfrahubDatabase, default_branch: Branch, hierarchical_location_data: dict[str, Node]
) -> None:
    node_ids = [value.id for value in hierarchical_location_data.values()]
    europe_id = hierarchical_location_data["europe"].id
    paris_id = hierarchical_location_data["paris"].id
    paris_r1_id = hierarchical_location_data["paris-r1"].id
    paris_r2_id = hierarchical_location_data["paris-r2"].id
    default_branch = await registry.get_branch(db=db, branch="main")
    query = await NodeListGetRelationshipsQuery.init(
        db=db,
        ids=node_ids,
        branch=default_branch,
    )
    await query.execute(db=db)
    grouped_peer_nodes = query.get_peers_group_by_node()
    assert grouped_peer_nodes.has_node(paris_id)
    child_peer_ids = grouped_peer_nodes.get_peer_ids(
        node_id=paris_id, rel_name="parent__child", direction=RelationshipDirection.INBOUND
    )
    assert child_peer_ids == {paris_r1_id, paris_r2_id}
    parent_peer_ids = grouped_peer_nodes.get_peer_ids(
        node_id=paris_id, rel_name="parent__child", direction=RelationshipDirection.OUTBOUND
    )
    assert parent_peer_ids == {europe_id}

    # check with inbound only filter
    query = await NodeListGetRelationshipsQuery.init(
        db=db,
        ids=node_ids,
        branch=default_branch,
        outbound_identifiers=[],
        inbound_identifiers=["parent__child"],
        bidirectional_identifiers=[],
    )
    await query.execute(db=db)
    grouped_peer_nodes = query.get_peers_group_by_node()
    assert grouped_peer_nodes.has_node(paris_id)
    child_peer_ids = grouped_peer_nodes.get_peer_ids(
        node_id=paris_id, rel_name="parent__child", direction=RelationshipDirection.INBOUND
    )
    assert child_peer_ids == {paris_r1_id, paris_r2_id}
    parent_peer_ids = grouped_peer_nodes.get_peer_ids(
        node_id=paris_id, rel_name="parent__child", direction=RelationshipDirection.OUTBOUND
    )
    assert not parent_peer_ids

    # check with outbound only filter
    query = await NodeListGetRelationshipsQuery.init(
        db=db,
        ids=node_ids,
        branch=default_branch,
        outbound_identifiers=["parent__child"],
        inbound_identifiers=[],
        bidirectional_identifiers=[],
    )
    await query.execute(db=db)
    grouped_peer_nodes = query.get_peers_group_by_node()
    assert grouped_peer_nodes.has_node(paris_id)
    child_peer_ids = grouped_peer_nodes.get_peer_ids(
        node_id=paris_id, rel_name="parent__child", direction=RelationshipDirection.INBOUND
    )
    assert not child_peer_ids
    parent_peer_ids = grouped_peer_nodes.get_peer_ids(
        node_id=paris_id, rel_name="parent__child", direction=RelationshipDirection.OUTBOUND
    )
    assert parent_peer_ids == {europe_id}


async def test_query_NodeListGetRelationshipsQuery_parallel_runtime(
    db: InfrahubDatabase,
    default_branch: Branch,
    person_tag_schema: None,
    neo4j_runtime_parallel: None,
) -> None:
    """Test all expected results are returned with the parallel runtime."""
    tags = []
    for i in range(10):
        tag = await Node.init(db=db, schema=InfrahubKind.TAG, branch=default_branch)
        await tag.new(db=db, name=f"Tag{i}", description=f"The Tag{i} tag")
        await tag.save(db=db)
        tags.append(tag)
    person = await Node.init(db=db, schema="TestPerson", branch=default_branch)
    await person.new(db=db, firstname="Test", lastname="Person", tags=tags)
    await person.save(db=db)

    query = await NodeListGetRelationshipsQuery.init(
        db=db,
        ids=[person.id],
        branch=default_branch,
    )
    await query.execute(db=db)

    # Verify all relationships are returned
    grouped_peer_nodes = query.get_peers_group_by_node()
    assert grouped_peer_nodes.has_node(person.id)
    peer_ids = grouped_peer_nodes.get_peer_ids(
        node_id=person.id, rel_name="builtintag__testperson", direction=RelationshipDirection.INBOUND
    )
    # Verify all 10 tags are returned
    expected_tag_ids = {tag.id for tag in tags}
    assert peer_ids == expected_tag_ids
    assert len(peer_ids) == 10


async def test_query_NodeDeleteQuery(
    db: InfrahubDatabase,
    default_branch: Branch,
    person_jack_tags_main: Node,
    tag_blue_main: Node,
) -> None:
    tags_before = await NodeManager.query(db=db, schema=InfrahubKind.TAG, branch=default_branch)

    query = await NodeDeleteQuery.init(db=db, node=tag_blue_main, branch=default_branch, user_id="abcd")
    await query.execute(db=db)

    tags_after = await NodeManager.query(db=db, schema=InfrahubKind.TAG, branch=default_branch)
    assert len(tags_after) == len(tags_before) - 1


async def test_query_NodeGetHierarchyQuery_ancestors(
    db: InfrahubDatabase,
    default_branch: Branch,
    hierarchical_location_data: dict[str, Node],
) -> None:
    node_schema = registry.schema.get(name="LocationRack", branch=default_branch)

    europe = hierarchical_location_data["europe"]
    paris = hierarchical_location_data["paris"]
    paris_r1 = hierarchical_location_data["paris-r1"]

    query = await NodeGetHierarchyQuery.init(
        db=db,
        direction=RelationshipHierarchyDirection.ANCESTORS,
        node_id=paris_r1.id,
        node_schema=node_schema,
        branch=default_branch,
    )
    await query.execute(db=db)
    assert sorted(query.get_peer_ids()) == sorted([paris.id, europe.id])


async def test_query_NodeGetHierarchyQuery_filters(
    db: InfrahubDatabase,
    default_branch: Branch,
    hierarchical_location_data: dict[str, Node],
) -> None:
    node_schema = registry.schema.get(name="LocationRack", branch=default_branch)

    europe = hierarchical_location_data["europe"]

    ids_to_names = {value.id: value for value in hierarchical_location_data.values()}

    query = await NodeGetHierarchyQuery.init(
        db=db,
        direction=RelationshipHierarchyDirection.DESCENDANTS,
        node_id=europe.id,
        filters={"descendants__status__value": "online"},
        node_schema=node_schema,
        branch=default_branch,
    )

    await query.execute(db=db)
    descendants_ids = list(query.get_peer_ids())
    descendants_names = [ids_to_names[descendants_id].name.value for descendants_id in descendants_ids]

    assert sorted(descendants_names) == ["london", "london-r1", "paris", "paris-r1"]


@pytest.fixture
async def ticket_pool(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
) -> CoreNumberPool:
    await load_schema(db=db, schema=SchemaRoot(nodes=[TICKET]))
    registry.node[InfrahubKind.NUMBERPOOL] = CoreNumberPool
    pool = await CoreNumberPool.init(db=db, schema=InfrahubKind.NUMBERPOOL)
    await pool.new(db=db, name="ticket-pool", node=TICKET.kind, node_attribute="ticket_id", start_range=1, end_range=10)
    await pool.save(db=db)
    await add_pool_range(db=db, pool=pool, start=1, end=10)
    return pool


@dataclass(frozen=True)
class TrackingPoolReadScopeCase:
    name: str
    attribute_names: frozenset[str] | None
    """The attributes the read is told a pool can track; None places no limit."""
    expects_pool: bool
    loaded: frozenset[str]
    """Of `ticket_id` and `title`, the attributes read together with the pool tracking them."""


TRACKING_POOL_READ_SCOPE_CASES: list[TrackingPoolReadScopeCase] = [
    TrackingPoolReadScopeCase(
        name="unlimited", attribute_names=None, expects_pool=True, loaded=frozenset({"ticket_id", "title"})
    ),
    TrackingPoolReadScopeCase(
        name="naming_the_tracked_attribute",
        attribute_names=frozenset({"ticket_id"}),
        expects_pool=True,
        loaded=frozenset({"ticket_id"}),
    ),
    TrackingPoolReadScopeCase(
        name="naming_another_attribute",
        attribute_names=frozenset({"title"}),
        expects_pool=False,
        loaded=frozenset({"title"}),
    ),
    TrackingPoolReadScopeCase(
        name="naming_no_attribute", attribute_names=frozenset(), expects_pool=False, loaded=frozenset()
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(case, id=case.name) for case in TRACKING_POOL_READ_SCOPE_CASES])
async def test_query_NodeListGetAttributeQuery_tracking_pool_only_on_the_attributes_it_is_told_about(
    db: InfrahubDatabase, default_branch: Branch, ticket_pool: CoreNumberPool, test_case: TrackingPoolReadScopeCase
) -> None:
    ticket = await Node.init(db=db, schema=TICKET.kind, branch=default_branch)
    await ticket.new(db=db, title="scoped", ticket_id={"from_pool": {"id": ticket_pool.id}})
    await ticket.save(db=db)

    query = await NodeListGetAttributeQuery.init(
        db=db,
        ids=[ticket.id],
        branch=default_branch,
        include_metadata=MetadataOptions.TRACKING_POOL,
        tracking_pool_attribute_names=test_case.attribute_names,
    )
    await query.execute(db=db)

    attributes = query.get_attributes_group_by_node()[ticket.id].attrs
    expected = TrackingPool(pool_id=ticket_pool.id, provenance=PoolRecordProvenance.ALLOCATED)
    assert attributes["ticket_id"].tracking_pool == (expected if test_case.expects_pool else None)
    assert attributes["title"].tracking_pool is None
    assert {name for name in ("ticket_id", "title") if attributes[name].tracking_pool_loaded} == test_case.loaded
