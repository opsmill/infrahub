from __future__ import annotations

from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.constants import InfrahubKind, RelationshipCardinality, RelationshipDirection
from infrahub.core.diff.coordinator import DiffCoordinator
from infrahub.core.diff.merger.merger import DiffMerger
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.registry import registry
from infrahub.core.schema import AttributeSchema, NodeSchema, RelationshipSchema, SchemaRoot
from infrahub.core.timestamp import Timestamp
from infrahub.dependencies.registry import get_component_registry
from infrahub.exceptions import NodeNotFoundError
from infrahub.graphql.initialization import prepare_graphql_params
from tests.conftest import do_car_person_schema_unregistered
from tests.helpers.db_query_counter import CountingInfrahubDatabase
from tests.helpers.graphql import graphql

if TYPE_CHECKING:
    from graphql import ExecutionResult

    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

PROPERTIES = """
properties { is_protected updated_at source { id display_label __typename } owner { id } }
relationship_metadata { updated_at }
"""
CARS_WITH_THEIR_OWNER = f"""
query ($limit: Int) {{
    TestCar(limit: $limit) {{
        edges {{ node {{ name {{ value }} owner {{ node {{ name {{ value }} }} {PROPERTIES} }} }} }}
    }}
}}
"""
OWNERS_WITH_THEIR_CARS = f"""
query ($limit: Int) {{
    TestPerson(limit: $limit) {{
        edges {{ node {{ name {{ value }} cars {{ edges {{ node {{ name {{ value }} }} {PROPERTIES} }} }} }} }}
    }}
}}
"""


async def _execute_with_errors(
    db: InfrahubDatabase,
    branch: Branch,
    query: str,
    variables: dict[str, Any] | None = None,
    at: Timestamp | None = None,
) -> ExecutionResult:
    branch.update_schema_hash()
    async with db.start_session(read_only=True) as request_db:
        gql_params = await prepare_graphql_params(db=request_db, branch=branch, at=at)
        return await graphql(
            schema=gql_params.schema, source=query, context_value=gql_params.context, variable_values=variables or {}
        )


async def _execute(
    db: InfrahubDatabase,
    branch: Branch,
    query: str,
    variables: dict[str, Any] | None = None,
    at: Timestamp | None = None,
) -> dict[str, Any]:
    result = await _execute_with_errors(db=db, branch=branch, query=query, variables=variables, at=at)
    assert result.errors is None
    assert result.data
    return result.data


@dataclass
class RelationshipPropertiesDataset:
    feature_branch: Branch
    before_changes: Timestamp


@dataclass(frozen=True)
class CarRelationship:
    """The person who owns a car, and the account that is the source of the relationship between them."""

    person: str
    source: str | None


RELATIONSHIPS_BEFORE_CHANGES = {
    "car-Ada": CarRelationship(person="Ada", source="importer"),
    "car-Bea": CarRelationship(person="Bea", source="importer"),
    "car-Cid": CarRelationship(person="Cid", source=None),
    "car-Dan": CarRelationship(person="Dan", source="retired"),
}
RELATIONSHIPS_ON_MAIN = RELATIONSHIPS_BEFORE_CHANGES | {"car-Dan": CarRelationship(person="Dan", source=None)}
RELATIONSHIPS_ON_FEATURE_BRANCH = RELATIONSHIPS_ON_MAIN | {
    "car-Cid": CarRelationship(person="Ada", source="maintainer")
}


@dataclass(frozen=True)
class RelationshipReadCase:
    name: str
    on_feature_branch: bool
    before_changes: bool
    expected: dict[str, CarRelationship]


RELATIONSHIP_READ_CASES = [
    RelationshipReadCase(
        name="default_branch", on_feature_branch=False, before_changes=False, expected=RELATIONSHIPS_ON_MAIN
    ),
    RelationshipReadCase(
        name="default_branch_before_an_account_was_deleted",
        on_feature_branch=False,
        before_changes=True,
        expected=RELATIONSHIPS_BEFORE_CHANGES,
    ),
    RelationshipReadCase(
        name="feature_branch_that_moved_a_car",
        on_feature_branch=True,
        before_changes=False,
        expected=RELATIONSHIPS_ON_FEATURE_BRANCH,
    ),
]


def _read_relationship(person: str, edge: dict[str, Any]) -> CarRelationship:
    """Return the source of a relationship, after the check of the values that every relationship has."""
    properties = edge["properties"]
    assert properties["is_protected"] is True
    assert properties["updated_at"]
    assert properties["updated_at"] == edge["relationship_metadata"]["updated_at"]
    assert properties["owner"] is None

    source = properties["source"]
    if source is None:
        return CarRelationship(person=person, source=None)
    assert source["id"]
    assert source["__typename"] == InfrahubKind.ACCOUNT
    return CarRelationship(person=person, source=source["display_label"])


class TestPropertiesOfTheRelationshipsOfAPage:
    @pytest.fixture(scope="class")
    async def schema(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> SchemaBranch:
        return registry.schema.register_schema(
            schema=do_car_person_schema_unregistered(), branch=default_branch_scope_class.name
        )

    @pytest.fixture(scope="class")
    async def dataset(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, schema: SchemaBranch
    ) -> RelationshipPropertiesDataset:
        main = default_branch_scope_class
        accounts: dict[str, Node] = {}
        for name in ("importer", "maintainer", "retired"):
            account = await Node.init(db=db, schema=InfrahubKind.ACCOUNT, branch=main)
            await account.new(db=db, name=name, label=name, password="infrahub")
            await account.save(db=db)
            accounts[name] = account

        people: dict[str, Node] = {}
        cars: dict[str, Node] = {}
        for car_name, car_relationship in RELATIONSHIPS_BEFORE_CHANGES.items():
            person = await Node.init(db=db, schema="TestPerson", branch=main)
            await person.new(db=db, name=car_relationship.person)
            await person.save(db=db)
            people[car_relationship.person] = person

            relationship: dict[str, Any] = {"id": person.id, "_relation__is_protected": True}
            if car_relationship.source:
                relationship["_relation__source"] = accounts[car_relationship.source].id
            car = await Node.init(db=db, schema="TestCar", branch=main)
            await car.new(db=db, name=car_name, owner=relationship)
            await car.save(db=db)
            cars[car_name] = car
        before_changes = Timestamp()

        await accounts["retired"].delete(db=db)

        feature_branch = await create_branch(branch_name="relationship-properties", db=db)
        car = await NodeManager.get_one(db=db, id=cars["car-Cid"].id, branch=feature_branch, raise_on_error=True)
        await car.get_relationship("owner").update(
            db=db,
            data={
                "id": people["Ada"].id,
                "_relation__is_protected": True,
                "_relation__source": accounts["maintainer"].id,
            },
        )
        await car.save(db=db)
        return RelationshipPropertiesDataset(feature_branch=feature_branch, before_changes=before_changes)

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in RELATIONSHIP_READ_CASES])
    async def test_properties_follow_the_branch_and_the_time(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        dataset: RelationshipPropertiesDataset,
        case: RelationshipReadCase,
    ) -> None:
        branch = dataset.feature_branch if case.on_feature_branch else default_branch_scope_class
        at = dataset.before_changes if case.before_changes else None

        cars = await _execute(db=db, branch=branch, at=at, query=CARS_WITH_THEIR_OWNER)
        people = await _execute(db=db, branch=branch, at=at, query=OWNERS_WITH_THEIR_CARS)

        assert {
            edge["node"]["name"]["value"]: _read_relationship(
                person=edge["node"]["owner"]["node"]["name"]["value"], edge=edge["node"]["owner"]
            )
            for edge in cars["TestCar"]["edges"]
        } == case.expected
        assert {
            car["node"]["name"]["value"]: _read_relationship(person=edge["node"]["name"]["value"], edge=car)
            for edge in people["TestPerson"]["edges"]
            for car in edge["node"]["cars"]["edges"]
        } == case.expected

    @pytest.mark.parametrize(
        ("kind", "query"),
        [
            pytest.param("TestCar", CARS_WITH_THEIR_OWNER, id="cardinality_one"),
            pytest.param("TestPerson", OWNERS_WITH_THEIR_CARS, id="cardinality_many"),
        ],
    )
    async def test_the_number_of_queries_does_not_depend_on_the_number_of_nodes(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        dataset: RelationshipPropertiesDataset,
        kind: str,
        query: str,
    ) -> None:
        counting_db = CountingInfrahubDatabase.from_db(db=db)

        small_page = await _execute(
            db=counting_db, branch=default_branch_scope_class, query=query, variables={"limit": 2}
        )
        queries_of_small_page = dict(counting_db.query_counts)
        counting_db.reset_counts()
        large_page = await _execute(
            db=counting_db, branch=default_branch_scope_class, query=query, variables={"limit": 4}
        )

        assert len(small_page[kind]["edges"]) == 2
        assert len(large_page[kind]["edges"]) == 4
        assert dict(counting_db.query_counts) == queries_of_small_page
        assert counting_db.count_for("relationship_get_peer") == 1

    async def test_relationships_without_a_source_need_no_query_for_it(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, dataset: RelationshipPropertiesDataset
    ) -> None:
        counting_db = CountingInfrahubDatabase.from_db(db=db)
        query = """
        query {
            TestCar(name__value: "car-Cid") {
                edges { node { owner { node { id } properties { %s } } } }
            }
        }
        """

        await _execute(db=counting_db, branch=default_branch_scope_class, query=query % "is_protected")
        queries_without_source = dict(counting_db.query_counts)
        counting_db.reset_counts()
        data = await _execute(
            db=counting_db,
            branch=default_branch_scope_class,
            query=query % "is_protected source { id } owner { id }",
        )

        assert [edge["node"]["owner"]["properties"] for edge in data["TestCar"]["edges"]] == [
            {"is_protected": True, "source": None, "owner": None}
        ]
        assert dict(counting_db.query_counts) == queries_without_source

    async def test_the_human_friendly_id_of_a_peer_does_not_depend_on_the_selected_attributes(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, dataset: RelationshipPropertiesDataset
    ) -> None:
        data = await _execute(
            db=db,
            branch=default_branch_scope_class,
            query="query { TestCar { edges { node { owner { node { hfid } properties { is_protected } } } } } }",
        )

        hfids = [edge["node"]["owner"]["node"]["hfid"] for edge in data["TestCar"]["edges"]]
        assert sorted(hfids) == [["Ada"], ["Bea"], ["Cid"], ["Dan"]]


SITE_KIND = "TestSite"
RACK_KIND = "TestRack"

RACK_WITH_NEIGHBORS_SCHEMA = SchemaRoot(
    nodes=[
        NodeSchema(name="Site", namespace="Test", attributes=[AttributeSchema(name="name", kind="Text", unique=True)]),
        NodeSchema(
            name="Rack",
            namespace="Test",
            inherit_from=[InfrahubKind.LINEAGESOURCE],
            attributes=[AttributeSchema(name="name", kind="Text", unique=True)],
            relationships=[
                RelationshipSchema(
                    name="site",
                    peer=SITE_KIND,
                    identifier="rack__site",
                    cardinality=RelationshipCardinality.ONE,
                    optional=True,
                ),
                RelationshipSchema(
                    name="neighbor",
                    peer=RACK_KIND,
                    identifier="rack__neighbor",
                    cardinality=RelationshipCardinality.ONE,
                    direction=RelationshipDirection.OUTBOUND,
                    optional=True,
                ),
                RelationshipSchema(
                    name="spares",
                    peer=RACK_KIND,
                    identifier="rack__spares",
                    cardinality=RelationshipCardinality.MANY,
                    direction=RelationshipDirection.OUTBOUND,
                    optional=True,
                ),
            ],
        ),
    ]
)


@dataclass(frozen=True)
class UnreadablePeerCase:
    name: str
    selection: str
    on_rebased_branch: bool = False


UNREADABLE_PEER_CASES = [
    UnreadablePeerCase(
        name="peer_that_main_deleted_before_the_rebase",
        selection="site { node { id } properties { updated_at } }",
        on_rebased_branch=True,
    ),
    UnreadablePeerCase(
        name="peer_of_cardinality_one_with_two_active_sites",
        selection="neighbor { node { site { node { id } } } properties { updated_at } }",
    ),
    UnreadablePeerCase(
        name="peer_of_cardinality_one_with_two_active_sites_without_properties",
        selection="neighbor { node { site { node { id } } } }",
    ),
    UnreadablePeerCase(
        name="peer_of_cardinality_many_with_two_active_sites",
        selection="spares { edges { node { site { node { id } } } } }",
    ),
]


class TestPageWithAPeerThatCannotBeRead:
    @pytest.fixture(scope="class")
    async def rebased_branch(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> Branch:
        """Create four racks, of which `rack1` leads to a node that cannot be read, on main and on the returned branch.

        On the branch, `rack1` is at a site that main deleted. On main, `twice` has two active sites after a merge, and
        `rack1` has `twice` as its neighbor, as its spare, and as the source of its neighbor and of its name.
        """
        main = default_branch_scope_class
        registry.schema.register_schema(schema=RACK_WITH_NEIGHBORS_SCHEMA, branch=main.name)
        sites: dict[str, Node] = {}
        for name in ("paris", "lyon", "berlin"):
            sites[name] = await Node.init(db=db, schema=SITE_KIND, branch=main)
            await sites[name].new(db=db, name=name)
            await sites[name].save(db=db)
        racks: dict[str, Node] = {}
        for name, site, other_rack in (
            ("twice", None, None),
            ("rack3", "paris", None),
            ("rack2", "paris", "rack3"),
            ("rack1", "paris", "twice"),
        ):
            racks[name] = await Node.init(db=db, schema=RACK_KIND, branch=main)
            fields: dict[str, Any] = {"name": name}
            if other_rack:
                other_id = racks[other_rack].id
                fields = {
                    "name": {"value": name, "source": other_id},
                    "neighbor": {"id": other_id, "_relation__source": other_id},
                    "spares": [other_id],
                }
            await racks[name].new(db=db, site=sites[site] if site else None, **fields)
            await racks[name].save(db=db)

        rebased_branch = await create_branch(branch_name="rebased", db=db)
        await self._move_rack(db=db, rack=racks["rack1"], branch=rebased_branch, site=sites["lyon"])
        await sites["lyon"].delete(db=db)
        await rebased_branch.rebase(db=db)

        merged_branch = await create_branch(branch_name="merged", db=db)
        await self._move_rack(db=db, rack=racks["twice"], branch=merged_branch, site=sites["paris"])
        await self._move_rack(db=db, rack=racks["twice"], branch=main, site=sites["berlin"])
        component_registry = get_component_registry()
        diff_coordinator = await component_registry.get_component(DiffCoordinator, db=db, branch=merged_branch)
        await diff_coordinator.update_branch_diff(base_branch=main, diff_branch=merged_branch)
        diff_merger = await component_registry.get_component(DiffMerger, db=db, branch=merged_branch)
        await diff_merger.merge_graph(at=Timestamp())
        return rebased_branch

    @staticmethod
    async def _move_rack(db: InfrahubDatabase, rack: Node, branch: Branch, site: Node) -> None:
        rack = await NodeManager.get_one(db=db, id=rack.id, branch=branch, raise_on_error=True)
        await rack.get_relationship("site").update(db=db, data=site)
        await rack.save(db=db)

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in UNREADABLE_PEER_CASES])
    async def test_the_other_nodes_of_the_page_are_returned(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        rebased_branch: Branch,
        case: UnreadablePeerCase,
    ) -> None:
        result = await _execute_with_errors(
            db=db,
            branch=rebased_branch if case.on_rebased_branch else default_branch_scope_class,
            query=f"query {{ TestRack {{ edges {{ node {{ name {{ value }} {case.selection} }} }} }} }}",
        )

        assert result.data
        racks = [edge["node"] for edge in result.data["TestRack"]["edges"]]
        assert racks.count(None) == 1
        assert {rack["name"]["value"] for rack in racks if rack} == {"rack2", "rack3", "twice"}
        assert result.errors is not None
        assert len(result.errors) == 1

    async def test_a_source_with_two_active_sites_is_returned_without_a_site(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, rebased_branch: Branch
    ) -> None:
        data = await _execute(
            db=db,
            branch=default_branch_scope_class,
            query="""
            query {
                TestRack(name__values: ["rack1", "rack2"]) {
                    edges { node { name { value } neighbor { properties { source { ...rack } } } } }
                }
            }
            fragment rack on TestRack { name { value } site { node { name { value } } } }
            """,
        )

        assert {
            edge["node"]["name"]["value"]: edge["node"]["neighbor"]["properties"]["source"]
            for edge in data["TestRack"]["edges"]
        } == {
            "rack1": {"name": {"value": "twice"}, "site": {"node": None}},
            "rack2": {"name": {"value": "rack3"}, "site": {"node": {"name": {"value": "paris"}}}},
        }

    async def test_a_source_of_an_attribute_with_two_active_sites_is_returned_without_a_site(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, rebased_branch: Branch
    ) -> None:
        data = await _execute(
            db=db,
            branch=default_branch_scope_class,
            query="""
            query {
                TestRack(name__values: ["rack1", "rack2"]) {
                    edges { node { name { value source { ...rack } } } }
                }
            }
            fragment rack on TestRack { name { value } site { node { name { value } } } }
            """,
        )

        assert {
            edge["node"]["name"]["value"]: edge["node"]["name"]["source"] for edge in data["TestRack"]["edges"]
        } == {
            "rack1": {"name": {"value": "twice"}, "site": {"node": None}},
            "rack2": {"name": {"value": "rack3"}, "site": {"node": {"name": {"value": "paris"}}}},
        }


DELETED_PEER_SELECTIONS = [
    pytest.param("site { node { id } properties { updated_at } }", id="cardinality_one"),
    pytest.param("spares { edges { node { id } } }", id="cardinality_many"),
    pytest.param("spares { edges { node { id } properties { updated_at } } }", id="cardinality_many_with_properties"),
]


class TestPageThatSharesADeletedPeer:
    @pytest.fixture(scope="class")
    async def rebased_branch(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> Branch:
        """Create five racks on a branch, of which four lead to the same site and the same spare that main deleted."""
        main = default_branch_scope_class
        registry.schema.register_schema(schema=RACK_WITH_NEIGHBORS_SCHEMA, branch=main.name)
        peers: dict[str, Node] = {}
        for kind, name in ((SITE_KIND, "paris"), (SITE_KIND, "lyon"), (RACK_KIND, "kept"), (RACK_KIND, "scrapped")):
            peers[name] = await Node.init(db=db, schema=kind, branch=main)
            await peers[name].new(db=db, name=name)
            await peers[name].save(db=db)

        rebased_branch = await create_branch(branch_name="shares-a-deleted-peer", db=db)
        for name, site, spares in (
            ("whole", "paris", ["kept"]),
            ("lost1", "lyon", ["scrapped"]),
            ("lost2", "lyon", ["scrapped", "kept"]),
            ("lost3", "lyon", ["scrapped"]),
            ("lost4", "lyon", ["scrapped"]),
        ):
            rack = await Node.init(db=db, schema=RACK_KIND, branch=rebased_branch)
            await rack.new(db=db, name=name, site=peers[site], spares=[peers[spare].id for spare in spares])
            await rack.save(db=db)
        for name in ("lyon", "scrapped"):
            await peers[name].delete(db=db)
        await rebased_branch.rebase(db=db)
        return rebased_branch

    @pytest.mark.parametrize("selection", DELETED_PEER_SELECTIONS)
    async def test_the_number_of_queries_does_not_depend_on_the_number_of_nodes(
        self, db: InfrahubDatabase, rebased_branch: Branch, selection: str
    ) -> None:
        counting_db = CountingInfrahubDatabase.from_db(db=db)
        query = f"""
        query ($racks: [String]) {{
            TestRack(name__values: $racks) {{ edges {{ node {{ name {{ value }} {selection} }} }} }}
        }}
        """

        await _execute_with_errors(
            db=counting_db, branch=rebased_branch, query=query, variables={"racks": ["whole", "lost1"]}
        )
        queries_of_small_page = dict(counting_db.query_counts)
        counting_db.reset_counts()
        result = await _execute_with_errors(
            db=counting_db,
            branch=rebased_branch,
            query=query,
            variables={"racks": ["whole", "lost1", "lost2", "lost3", "lost4"]},
        )

        assert dict(counting_db.query_counts) == queries_of_small_page
        assert counting_db.count_for("relationship_get_peer") == 1
        assert result.data
        racks = [edge["node"] for edge in result.data["TestRack"]["edges"]]
        assert racks.count(None) == 4
        assert [rack["name"]["value"] for rack in racks if rack] == ["whole"]
        assert result.errors is not None
        assert len(result.errors) == 4

    async def test_a_read_of_the_peers_fails_unless_missing_peers_are_accepted(
        self, db: InfrahubDatabase, rebased_branch: Branch
    ) -> None:
        rack = await NodeManager.get_one_by_default_filter(
            db=db, id="lost2", kind=RACK_KIND, branch=rebased_branch, raise_on_error=True
        )
        read_peers = partial(
            NodeManager.query_peers,
            db=db,
            ids=[rack.get_id()],
            source_kind=RACK_KIND,
            schema=rack.get_schema().get_relationship("spares"),
            filters={},
            branch=rebased_branch,
            fetch_peers=True,
        )

        with pytest.raises(KeyError):
            await read_peers()

        relationships = await read_peers(raise_on_missing_peer=False)
        assert sorted(relationship.get_peer_in_hand() is None for relationship in relationships) == [False, True]
        assert all(relationship.get_peer_id() for relationship in relationships)


IMPORTER_KIND = "TestImporter"
IMPORTER_HUMAN_FRIENDLY_ID = ["name__value", "site__name__value"]


def _get_importer_schema(human_friendly_id: list[str] | None, display_label: str | None = None) -> SchemaRoot:
    return SchemaRoot(
        nodes=[
            NodeSchema(
                name="Site", namespace="Test", attributes=[AttributeSchema(name="name", kind="Text", unique=True)]
            ),
            NodeSchema(
                name="Importer",
                namespace="Test",
                inherit_from=[InfrahubKind.LINEAGESOURCE],
                human_friendly_id=human_friendly_id,
                display_label=display_label,
                attributes=[AttributeSchema(name="name", kind="Text")],
                relationships=[RelationshipSchema(name="site", peer=SITE_KIND, cardinality="one", optional=False)],
            ),
            NodeSchema(
                name="Rack",
                namespace="Test",
                attributes=[AttributeSchema(name="name", kind="Text")],
                relationships=[
                    RelationshipSchema(
                        name="site", peer=SITE_KIND, identifier="rack__site", cardinality="one", optional=False
                    )
                ],
            ),
        ]
    )


async def _create_rack_with_source(db: InfrahubDatabase, branch: Branch, name: str, site: Node, source: Node) -> None:
    rack = await Node.init(db=db, schema=RACK_KIND, branch=branch)
    await rack.new(
        db=db,
        name={"value": name, "source": source.id},
        site={"id": site.id, "_relation__source": source.id},
    )
    await rack.save(db=db)


@dataclass
class UnstoredLabelDataset:
    before_upgrade: Timestamp
    rebased_branch: Branch


@dataclass(frozen=True)
class UnstoredLabelCase:
    label: str
    before_upgrade: bool
    expected: dict[str, list[str] | str]


UNSTORED_LABEL_CASES = [
    UnstoredLabelCase(
        label="hfid",
        before_upgrade=False,
        expected={name: [name, "paris"] for name in ("first", "second", "third")},
    ),
    UnstoredLabelCase(
        label="display_label",
        before_upgrade=True,
        expected={name: f"{name} in paris" for name in ("first", "second", "third")},
    ),
]


class TestSourcesWithoutAStoredLabel:
    @pytest.fixture(scope="class")
    async def dataset(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> UnstoredLabelDataset:
        """Create two racks for each of three sources, whose HFID is defined after they are saved.

        An upgrade after `before_upgrade` stores the display labels. On the rebased branch, the source `lost` is at a site
        that main deleted.
        """
        main = default_branch_scope_class
        display_label = "{{ name__value }} in {{ site__name__value }}"
        registry.schema.register_schema(
            schema=_get_importer_schema(human_friendly_id=None, display_label=display_label), branch=main.name
        )
        sites: dict[str, Node] = {}
        for site_name in ("paris", "lyon"):
            sites[site_name] = await Node.init(db=db, schema=SITE_KIND, branch=main)
            await sites[site_name].new(db=db, name=site_name)
            await sites[site_name].save(db=db)
        for importer_name in ("first", "second", "third"):
            importer = await Node.init(db=db, schema=IMPORTER_KIND, branch=main)
            await importer.new(db=db, name=importer_name, site=sites["paris"])
            await importer.save(db=db)
            for rack_number in (1, 2):
                await _create_rack_with_source(
                    db=db, branch=main, name=f"{importer_name}-{rack_number}", site=sites["paris"], source=importer
                )
        before_upgrade = Timestamp()
        await db.execute_query(
            query="""
            MATCH (:TestImporter)-[r:HAS_ATTRIBUTE]->(:Attribute {name: "display_label"})
            SET r.from = $upgraded_at
            """,
            params={"upgraded_at": Timestamp().to_string()},
        )

        rebased_branch = await create_branch(branch_name="rebased", db=db)
        lost = await Node.init(db=db, schema=IMPORTER_KIND, branch=rebased_branch)
        await lost.new(db=db, name="lost", site=sites["lyon"])
        await lost.save(db=db)
        await _create_rack_with_source(db=db, branch=rebased_branch, name="lost-1", site=sites["paris"], source=lost)
        await sites["lyon"].delete(db=db)
        await rebased_branch.rebase(db=db)

        for branch in (main, rebased_branch):
            registry.schema.register_schema(
                schema=_get_importer_schema(human_friendly_id=IMPORTER_HUMAN_FRIENDLY_ID, display_label=display_label),
                branch=branch.name,
            )
        return UnstoredLabelDataset(before_upgrade=before_upgrade, rebased_branch=rebased_branch)

    @staticmethod
    def _get_query(label: str) -> str:
        return """
        query ($racks: [String]) {
            TestRack(name__values: $racks) {
                edges {
                    node {
                        name { value source { %(label)s } }
                        site { node { id } properties { source { %(label)s } } }
                    }
                }
            }
        }
        """ % {"label": label}

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.label) for case in UNSTORED_LABEL_CASES])
    async def test_the_sources_of_a_page_have_a_complete_label(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        dataset: UnstoredLabelDataset,
        case: UnstoredLabelCase,
    ) -> None:
        data = await _execute(
            db=db,
            branch=default_branch_scope_class,
            at=dataset.before_upgrade if case.before_upgrade else None,
            query=self._get_query(label=case.label),
        )

        racks = [edge["node"] for edge in data["TestRack"]["edges"]]
        expected = {
            f"{source_name}-{rack_number}": {case.label: label}
            for source_name, label in case.expected.items()
            for rack_number in (1, 2)
        }
        assert {rack["name"]["value"]: rack["name"]["source"] for rack in racks} == expected
        assert {rack["name"]["value"]: rack["site"]["properties"]["source"] for rack in racks} == expected

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.label) for case in UNSTORED_LABEL_CASES])
    async def test_the_number_of_queries_does_not_depend_on_the_number_of_sources(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        dataset: UnstoredLabelDataset,
        case: UnstoredLabelCase,
    ) -> None:
        counting_db = CountingInfrahubDatabase.from_db(db=db)
        at = dataset.before_upgrade if case.before_upgrade else None
        query = self._get_query(label=case.label)

        await _execute(
            db=counting_db, branch=default_branch_scope_class, at=at, query=query, variables={"racks": ["first-1"]}
        )
        queries_for_one_source = dict(counting_db.query_counts)
        counting_db.reset_counts()
        await _execute(
            db=counting_db,
            branch=default_branch_scope_class,
            at=at,
            query=query,
            variables={"racks": ["first-1", "second-1", "third-1"]},
        )

        assert dict(counting_db.query_counts) == queries_for_one_source

    async def test_a_label_that_needs_a_deleted_peer_fails_for_its_source_only(
        self, db: InfrahubDatabase, dataset: UnstoredLabelDataset
    ) -> None:
        result = await _execute_with_errors(
            db=db,
            branch=dataset.rebased_branch,
            query="""
            query {
                TestRack(name__values: ["first-1", "lost-1"]) {
                    edges { node { name { value } site { properties { source { hfid } } } } }
                }
            }
            """,
        )

        assert result.data
        assert {
            edge["node"]["name"]["value"]: edge["node"]["site"]["properties"]["source"]
            for edge in result.data["TestRack"]["edges"]
        } == {"first-1": {"hfid": ["first", "paris"]}, "lost-1": None}
        assert result.errors is not None
        assert len(result.errors) == 1
        assert isinstance(result.errors[0].original_error, NodeNotFoundError)
