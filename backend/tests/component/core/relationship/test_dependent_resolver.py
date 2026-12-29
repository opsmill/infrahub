from dataclasses import dataclass
from typing import Any

import pytest

from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.constants import RelationshipCardinality, RelationshipDirection
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.query.dependent_nodes import (
    MAX_PEER_EDGES_WITHOUT_NAME_COUNT,
    DependentNodesNameCountQuery,
    DependentNodesQuery,
    DependentNodesStartCounts,
    DependentNodesStartQuery,
)
from infrahub.core.query.dependent_nodes_builder import DependentNodesQueryBuilder
from infrahub.core.relationship.dependent_resolver import QueryDependentNodeResolver
from infrahub.core.schema import AttributeSchema, NodeSchema, SchemaRoot
from infrahub.core.schema.relationship_schema import RelationshipSchema
from infrahub.database import InfrahubDatabase

TREE_NODE_KIND = "TestingTreeNode"
TREE_RELATIONSHIP_IDENTIFIER = "testingtreenode__testingtreenode"
RELATED_RELATIONSHIP_IDENTIFIER = "testingtreenode__related"

# a kind whose relationships point at its own kind: `parent` and `children` share one identifier and
# are told apart only by the direction of the edges around the Relationship vertex, and `related` has no direction
TREE_NODE = NodeSchema(
    name="TreeNode",
    namespace="Testing",
    generate_profile=False,
    attributes=[AttributeSchema(name="name", kind="Text", unique=True)],
    relationships=[
        RelationshipSchema(
            name="parent",
            peer=TREE_NODE_KIND,
            identifier=TREE_RELATIONSHIP_IDENTIFIER,
            cardinality=RelationshipCardinality.ONE,
            direction=RelationshipDirection.OUTBOUND,
            optional=True,
        ),
        RelationshipSchema(
            name="children",
            peer=TREE_NODE_KIND,
            identifier=TREE_RELATIONSHIP_IDENTIFIER,
            cardinality=RelationshipCardinality.MANY,
            direction=RelationshipDirection.INBOUND,
            optional=True,
        ),
        RelationshipSchema(
            name="related",
            peer=TREE_NODE_KIND,
            identifier=RELATED_RELATIONSHIP_IDENTIFIER,
            cardinality=RelationshipCardinality.MANY,
            direction=RelationshipDirection.BIDIR,
            optional=True,
        ),
    ],
)


def _owner_relationship(default_branch: Branch) -> RelationshipSchema:
    car_schema = registry.schema.get("TestCar", branch=default_branch)
    return car_schema.get_relationship("owner")


class TestDependentNodeResolver:
    async def test_resolves_nodes_referencing_changed_peers(
        self,
        db: InfrahubDatabase,
        car_accord_main: Node,
        car_volt_main: Node,
        car_prius_main: Node,
        car_camry_main: Node,
        person_john_main: Node,
        default_branch: Branch,
    ) -> None:
        resolver = QueryDependentNodeResolver(db=db, branch=default_branch)

        dependents = await resolver.resolve(
            node_kind="TestCar",
            relationship_identifier=_owner_relationship(default_branch).get_identifier(),
            relationship_direction=_owner_relationship(default_branch).direction,
            peer_uuids=[person_john_main.id],
        )

        # the cars owned by john, and not those owned by anyone else
        assert dependents == {car_accord_main.id, car_volt_main.id, car_prius_main.id}
        assert car_camry_main.id not in dependents

    async def test_empty_peer_uuids_returns_empty(
        self, db: InfrahubDatabase, car_accord_main: Node, default_branch: Branch
    ) -> None:
        resolver = QueryDependentNodeResolver(db=db, branch=default_branch)

        dependents = await resolver.resolve(
            node_kind="TestCar",
            relationship_identifier=_owner_relationship(default_branch).get_identifier(),
            relationship_direction=_owner_relationship(default_branch).direction,
            peer_uuids=[],
        )

        assert dependents == set()

    async def test_covers_default_branch_changes_made_after_the_branch_forked(
        self,
        db: InfrahubDatabase,
        car_accord_main: Node,
        person_john_main: Node,
        default_branch: Branch,
    ) -> None:
        # fork a branch, THEN add a car on the default branch after the fork
        feature_branch = await create_branch(branch_name="feature-branch", db=db)
        car_schema = registry.schema.get_node_schema("TestCar", branch=default_branch, duplicate=False)
        latecomer_car = await Node.init(db=db, schema=car_schema, branch=default_branch)
        await latecomer_car.new(db=db, name="latecomer", nbr_seats=2, is_electric=False, owner=person_john_main.id)
        await latecomer_car.save(db=db)

        resolver = QueryDependentNodeResolver(db=db, branch=feature_branch)

        dependents = await resolver.resolve(
            node_kind="TestCar",
            relationship_identifier=_owner_relationship(default_branch).get_identifier(),
            relationship_direction=_owner_relationship(default_branch).direction,
            peer_uuids=[person_john_main.id],
        )

        # validation runs against the current default branch, so a relationship added to default after
        # the fork is included even though the branch's own view predates it
        assert latecomer_car.id in dependents
        assert car_accord_main.id in dependents

    async def test_post_fork_default_branch_deletion_excludes_when_branch_is_silent(
        self,
        db: InfrahubDatabase,
        car_accord_main: Node,
        car_prius_main: Node,
        person_john_main: Node,
        default_branch: Branch,
    ) -> None:
        # after the fork, accord is deleted on the DEFAULT branch; the input branch never touches
        # it, so the default branch's latest state decides and accord is excluded
        input_branch = await create_branch(branch_name="silent-branch", db=db)
        accord_on_main = await NodeManager.get_one(db=db, id=car_accord_main.id, branch=default_branch)
        await accord_on_main.delete(db=db)

        resolver = QueryDependentNodeResolver(db=db, branch=input_branch)

        dependents = await resolver.resolve(
            node_kind="TestCar",
            relationship_identifier=_owner_relationship(default_branch).get_identifier(),
            relationship_direction=_owner_relationship(default_branch).direction,
            peer_uuids=[person_john_main.id],
        )

        assert car_accord_main.id not in dependents
        assert car_prius_main.id in dependents

    async def test_excludes_node_whose_relationship_is_deleted_on_input_branch(
        self,
        db: InfrahubDatabase,
        car_accord_main: Node,
        car_prius_main: Node,
        person_john_main: Node,
        default_branch: Branch,
    ) -> None:
        # accord's owner relationship is active on the default branch; delete it only on the input branch
        input_branch = await create_branch(branch_name="delete-branch", db=db)
        accord_on_branch = await NodeManager.get_one(db=db, id=car_accord_main.id, branch=input_branch)
        await accord_on_branch.delete(db=db)

        resolver = QueryDependentNodeResolver(db=db, branch=input_branch)

        dependents = await resolver.resolve(
            node_kind="TestCar",
            relationship_identifier=_owner_relationship(default_branch).get_identifier(),
            relationship_direction=_owner_relationship(default_branch).direction,
            peer_uuids=[person_john_main.id],
        )

        # the input-branch deletion overrides the default branch (it is what the merge will
        # produce), so accord is excluded; prius keeps its untouched relationship and stays
        assert car_accord_main.id not in dependents
        assert car_prius_main.id in dependents


# the relationships that each node of the tree is created with
TREE_NODES: dict[str, dict[str, str]] = {
    "root": {},
    "middle": {"parent": "root"},
    "leaf": {"parent": "middle"},
    "twig": {"parent": "middle"},
    "friend": {"related": "middle"},
}


async def _create_tree(db: InfrahubDatabase, branch: Branch) -> dict[str, Node]:
    registry.schema.register_schema(schema=SchemaRoot(nodes=[TREE_NODE]), branch=branch.name)
    nodes: dict[str, Node] = {}
    for name, relationships in TREE_NODES.items():
        peers: dict[str, Any] = {relationship: nodes[peer].id for relationship, peer in relationships.items()}
        node = await Node.init(db=db, schema=TREE_NODE_KIND, branch=branch)
        await node.new(db=db, name=name, **peers)
        await node.save(db=db)
        nodes[name] = node
    return nodes


@dataclass
class DependentsTestCase:
    name: str
    identifier: str
    direction: RelationshipDirection
    expected: set[str]
    """The names of the nodes that depend on `middle`."""
    on_changed_branch: bool = False


DEPENDENTS_TEST_CASES: list[DependentsTestCase] = [
    DependentsTestCase(
        name="outbound_finds_only_the_children",
        identifier=TREE_RELATIONSHIP_IDENTIFIER,
        direction=RelationshipDirection.OUTBOUND,
        expected={"leaf", "twig"},
    ),
    DependentsTestCase(
        name="inbound_finds_only_the_parent",
        identifier=TREE_RELATIONSHIP_IDENTIFIER,
        direction=RelationshipDirection.INBOUND,
        expected={"root"},
    ),
    DependentsTestCase(
        name="bidirectional_finds_the_related_node",
        identifier=RELATED_RELATIONSHIP_IDENTIFIER,
        direction=RelationshipDirection.BIDIR,
        expected={"friend"},
    ),
    DependentsTestCase(
        name="node_deleted_on_the_branch",
        identifier=TREE_RELATIONSHIP_IDENTIFIER,
        direction=RelationshipDirection.OUTBOUND,
        expected={"twig"},
        on_changed_branch=True,
    ),
    DependentsTestCase(
        name="relationship_removed_on_the_branch",
        identifier=RELATED_RELATIONSHIP_IDENTIFIER,
        direction=RelationshipDirection.BIDIR,
        expected=set(),
        on_changed_branch=True,
    ),
]


class TestDependentNodesFromEachStart:
    @pytest.fixture(scope="class")
    async def tree(self, db: InfrahubDatabase, default_branch_scope_class: Branch) -> dict[str, Node]:
        return await _create_tree(db=db, branch=default_branch_scope_class)

    @pytest.fixture(scope="class")
    async def changed_branch(self, db: InfrahubDatabase, tree: dict[str, Node]) -> Branch:
        """A branch that deletes `leaf` and removes the relationship between `friend` and `middle`."""
        branch = await create_branch(branch_name="changed-tree", db=db)
        leaf = await NodeManager.get_one(db=db, id=tree["leaf"].id, branch=branch, raise_on_error=True)
        await leaf.delete(db=db)
        friend = await NodeManager.get_one(db=db, id=tree["friend"].id, branch=branch, raise_on_error=True)
        await friend.get_relationship("related").update(db=db, data=[])
        await friend.save(db=db)
        return branch

    @pytest.mark.parametrize("start_from_peers", [True, False], ids=["from_peers", "from_kind"])
    @pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in DEPENDENTS_TEST_CASES])
    async def test_dependents(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        tree: dict[str, Node],
        changed_branch: Branch,
        test_case: DependentsTestCase,
        start_from_peers: bool,
    ) -> None:
        query = await DependentNodesQuery.init(
            db=db,
            branch=changed_branch if test_case.on_changed_branch else default_branch_scope_class,
            node_kind=TREE_NODE_KIND,
            relationship_identifier=test_case.identifier,
            relationship_direction=test_case.direction,
            peer_uuids=[tree["middle"].id],
            default_branch_name=default_branch_scope_class.name,
            start_from_peers=start_from_peers,
        )
        await query.execute(db=db)

        assert query.get_dependent_uuids() == {tree[name].id for name in test_case.expected}


# One more edge on the root puts it above the threshold for checking the name.
OTHER_RELATIONSHIPS = MAX_PEER_EDGES_WITHOUT_NAME_COUNT


@dataclass
class StartTestCase:
    name: str
    peer: str
    identifier: str
    direction: RelationshipDirection
    counts: DependentNodesStartCounts
    start_from_peers: bool


START_TEST_CASES: list[StartTestCase] = [
    StartTestCase(
        name="outbound",
        peer="middle",
        identifier=TREE_RELATIONSHIP_IDENTIFIER,
        direction=RelationshipDirection.OUTBOUND,
        counts=DependentNodesStartCounts(peer_edges=2, kind_edges=5 + 2 * OTHER_RELATIONSHIPS),
        start_from_peers=True,
    ),
    StartTestCase(
        name="inbound",
        peer="middle",
        identifier=TREE_RELATIONSHIP_IDENTIFIER,
        direction=RelationshipDirection.INBOUND,
        counts=DependentNodesStartCounts(peer_edges=2, kind_edges=3 + OTHER_RELATIONSHIPS),
        start_from_peers=True,
    ),
    StartTestCase(
        name="bidirectional",
        peer="middle",
        identifier=RELATED_RELATIONSHIP_IDENTIFIER,
        direction=RelationshipDirection.BIDIR,
        counts=DependentNodesStartCounts(peer_edges=2, kind_edges=5 + 2 * OTHER_RELATIONSHIPS),
        start_from_peers=True,
    ),
    StartTestCase(
        name="node_with_many_other_relationships",
        peer="root",
        identifier=TREE_RELATIONSHIP_IDENTIFIER,
        direction=RelationshipDirection.OUTBOUND,
        counts=DependentNodesStartCounts(peer_edges=1 + OTHER_RELATIONSHIPS, kind_edges=5 + 2 * OTHER_RELATIONSHIPS),
        start_from_peers=False,
    ),
    StartTestCase(
        name="node_with_many_relationships_of_the_requested_name",
        peer="root",
        identifier="testingtreenode__other",
        direction=RelationshipDirection.OUTBOUND,
        counts=DependentNodesStartCounts(peer_edges=1 + OTHER_RELATIONSHIPS, kind_edges=5 + 2 * OTHER_RELATIONSHIPS),
        start_from_peers=True,
    ),
    StartTestCase(
        name="node_with_most_relationships_of_the_kind",
        peer="twig",
        identifier=RELATED_RELATIONSHIP_IDENTIFIER,
        direction=RelationshipDirection.BIDIR,
        counts=DependentNodesStartCounts(
            peer_edges=1 + 2 * OTHER_RELATIONSHIPS, kind_edges=5 + 2 * OTHER_RELATIONSHIPS
        ),
        start_from_peers=False,
    ),
]


class TestDependentNodesStart:
    @pytest.fixture(scope="class")
    async def tree(self, db: InfrahubDatabase, default_branch_scope_class: Branch) -> dict[str, Node]:
        """The tree, where `twig` and `root` also have many relationships of another name."""
        nodes = await _create_tree(db=db, branch=default_branch_scope_class)
        await db.execute_query(
            query="""
            MATCH (twig:Node {uuid: $twig_uuid})
            MATCH (root:Node {uuid: $root_uuid})
            UNWIND range(1, $nbr_relationships) AS idx
            CREATE (twig)-[:IS_RELATED]->(:Relationship {name: "testingtreenode__other"})-[:IS_RELATED]->(root)
            CREATE (twig)-[:IS_RELATED]->(:Relationship {name: "testingtreenode__other"})
            """,
            params={
                "twig_uuid": nodes["twig"].id,
                "root_uuid": nodes["root"].id,
                "nbr_relationships": OTHER_RELATIONSHIPS,
            },
        )
        return nodes

    @pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in START_TEST_CASES])
    async def test_counts(self, db: InfrahubDatabase, tree: dict[str, Node], test_case: StartTestCase) -> None:
        query = DependentNodesStartQuery(
            node_kind=TREE_NODE_KIND,
            relationship_direction=test_case.direction,
            peer_uuids=[tree[test_case.peer].id],
        )
        await query.execute(db=db)

        assert query.get_counts() == test_case.counts

    @pytest.mark.parametrize(
        ("identifier", "expected"),
        [
            ("testingtreenode__other", OTHER_RELATIONSHIPS + 1),
            (TREE_RELATIONSHIP_IDENTIFIER, 3),
            ("testingtreenode__absent", 0),
        ],
    )
    async def test_bounded_name_count(
        self, db: InfrahubDatabase, tree: dict[str, Node], identifier: str, expected: int
    ) -> None:
        query = DependentNodesNameCountQuery(relationship_identifier=identifier, count_limit=OTHER_RELATIONSHIPS + 1)
        await query.execute(db=db)
        assert query.get_count() == expected

    @pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in START_TEST_CASES])
    async def test_selected_start(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        tree: dict[str, Node],
        test_case: StartTestCase,
    ) -> None:
        query = await DependentNodesQueryBuilder(db=db).build(
            branch=default_branch_scope_class,
            node_kind=TREE_NODE_KIND,
            relationship_identifier=test_case.identifier,
            relationship_direction=test_case.direction,
            peer_uuids=[tree[test_case.peer].id],
            default_branch_name=default_branch_scope_class.name,
        )

        assert query.start_from_peers is test_case.start_from_peers
