from __future__ import annotations

from dataclasses import dataclass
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
properties { is_protected updated_at source { id display_label __typename } owner { id display_label __typename } }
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
class CarOwnership:
    """The person who owns a car, and the accounts that the relationship between them names."""

    person: str
    source: str | None
    owner: str | None


OWNERSHIPS_BEFORE_CHANGES = {
    "car-Ada": CarOwnership(person="Ada", source="importer", owner="maintainer"),
    "car-Bea": CarOwnership(person="Bea", source="importer", owner="importer"),
    "car-Cid": CarOwnership(person="Cid", source=None, owner=None),
    "car-Dan": CarOwnership(person="Dan", source="retired", owner=None),
}
OWNERSHIPS_ON_MAIN = OWNERSHIPS_BEFORE_CHANGES | {"car-Dan": CarOwnership(person="Dan", source=None, owner=None)}
OWNERSHIPS_ON_FEATURE_BRANCH = OWNERSHIPS_ON_MAIN | {
    "car-Cid": CarOwnership(person="Ada", source="maintainer", owner=None)
}


@dataclass(frozen=True)
class OwnershipReadCase:
    name: str
    on_feature_branch: bool
    before_changes: bool
    expected: dict[str, CarOwnership]


OWNERSHIP_READ_CASES = [
    OwnershipReadCase(
        name="default_branch", on_feature_branch=False, before_changes=False, expected=OWNERSHIPS_ON_MAIN
    ),
    OwnershipReadCase(
        name="default_branch_before_an_account_was_deleted",
        on_feature_branch=False,
        before_changes=True,
        expected=OWNERSHIPS_BEFORE_CHANGES,
    ),
    OwnershipReadCase(
        name="feature_branch_that_moved_a_car",
        on_feature_branch=True,
        before_changes=False,
        expected=OWNERSHIPS_ON_FEATURE_BRANCH,
    ),
]


def _read_ownership(person: str, edge: dict[str, Any]) -> CarOwnership:
    """Return the accounts of a relationship, after the check of the values that every relationship has."""
    properties = edge["properties"]
    assert properties["is_protected"] is True
    assert properties["updated_at"]
    assert properties["updated_at"] == edge["relationship_metadata"]["updated_at"]

    names: dict[str, str | None] = {}
    for name in ("source", "owner"):
        account = properties[name]
        if account is not None:
            assert account["id"]
            assert account["__typename"] == InfrahubKind.ACCOUNT
        names[name] = account and account["display_label"]
    return CarOwnership(person=person, source=names["source"], owner=names["owner"])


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
        for car_name, ownership in OWNERSHIPS_BEFORE_CHANGES.items():
            person = await Node.init(db=db, schema="TestPerson", branch=main)
            await person.new(db=db, name=ownership.person)
            await person.save(db=db)
            people[ownership.person] = person

            relationship: dict[str, Any] = {"id": person.id, "_relation__is_protected": True}
            if ownership.source:
                relationship["_relation__source"] = accounts[ownership.source].id
            if ownership.owner:
                relationship["_relation__owner"] = accounts[ownership.owner].id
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

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in OWNERSHIP_READ_CASES])
    async def test_properties_follow_the_branch_and_the_time(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        dataset: RelationshipPropertiesDataset,
        case: OwnershipReadCase,
    ) -> None:
        branch = dataset.feature_branch if case.on_feature_branch else default_branch_scope_class
        at = dataset.before_changes if case.before_changes else None

        cars = await _execute(db=db, branch=branch, at=at, query=CARS_WITH_THEIR_OWNER)
        people = await _execute(db=db, branch=branch, at=at, query=OWNERS_WITH_THEIR_CARS)

        assert {
            edge["node"]["name"]["value"]: _read_ownership(
                person=edge["node"]["owner"]["node"]["name"]["value"], edge=edge["node"]["owner"]
            )
            for edge in cars["TestCar"]["edges"]
        } == case.expected
        assert {
            car["node"]["name"]["value"]: _read_ownership(person=edge["node"]["name"]["value"], edge=car)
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

    async def test_relationships_without_source_and_owner_need_no_query_for_them(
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
        queries_without_accounts = dict(counting_db.query_counts)
        counting_db.reset_counts()
        data = await _execute(
            db=counting_db,
            branch=default_branch_scope_class,
            query=query % "is_protected source { id } owner { id }",
        )

        assert [edge["node"]["owner"]["properties"] for edge in data["TestCar"]["edges"]] == [
            {"is_protected": True, "source": None, "owner": None}
        ]
        assert dict(counting_db.query_counts) == queries_without_accounts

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
        `rack1` has `twice` as its neighbor, as its spare, and as the source of its neighbor.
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
            peers: dict[str, Any] = {}
            if other_rack:
                other_id = racks[other_rack].id
                peers = {"neighbor": {"id": other_id, "_relation__source": other_id}, "spares": [other_id]}
            await racks[name].new(db=db, name=name, site=sites[site] if site else None, **peers)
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

    async def test_the_other_sources_of_the_page_are_returned(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, rebased_branch: Branch
    ) -> None:
        result = await _execute_with_errors(
            db=db,
            branch=default_branch_scope_class,
            query="""
            query {
                TestRack(name__values: ["rack1", "rack2"]) {
                    edges {
                        node {
                            name { value }
                            neighbor {
                                properties { source { ... on TestRack { site { node { name { value } } } } } }
                            }
                        }
                    }
                }
            }
            """,
        )

        assert result.data
        assert {
            edge["node"]["name"]["value"]: edge["node"]["neighbor"]["properties"]["source"]
            for edge in result.data["TestRack"]["edges"]
        } == {"rack1": None, "rack2": {"site": {"node": {"name": {"value": "paris"}}}}}
        assert result.errors is not None
        assert len(result.errors) == 1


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


async def _create_racks_with_sources(db: InfrahubDatabase) -> None:
    site = await Node.init(db=db, schema=SITE_KIND)
    await site.new(db=db, name="paris")
    await site.save(db=db)
    for importer_name in ("first", "second", "third"):
        importer = await Node.init(db=db, schema=IMPORTER_KIND)
        await importer.new(db=db, name=importer_name, site=site)
        await importer.save(db=db)
        for rack_number in (1, 2):
            rack = await Node.init(db=db, schema=RACK_KIND)
            await rack.new(
                db=db,
                name={"value": f"{importer_name}-{rack_number}", "source": importer.id},
                site={"id": site.id, "_relation__source": importer.id},
            )
            await rack.save(db=db)


async def test_the_sources_of_a_page_have_a_complete_human_friendly_id_before_it_is_stored(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
) -> None:
    registry.schema.register_schema(schema=_get_importer_schema(human_friendly_id=None), branch=default_branch.name)
    await _create_racks_with_sources(db=db)
    registry.schema.register_schema(
        schema=_get_importer_schema(human_friendly_id=IMPORTER_HUMAN_FRIENDLY_ID), branch=default_branch.name
    )

    data = await _execute(
        db=db,
        branch=default_branch,
        query="""
        query {
            TestRack {
                edges {
                    node { name { value source { hfid } } site { node { id } properties { source { hfid } } } }
                }
            }
        }
        """,
    )

    racks = [edge["node"] for edge in data["TestRack"]["edges"]]
    expected = {
        f"{importer_name}-{rack_number}": {"hfid": [importer_name, "paris"]}
        for importer_name in ("first", "second", "third")
        for rack_number in (1, 2)
    }
    assert {rack["name"]["value"]: rack["name"]["source"] for rack in racks} == expected
    assert {rack["name"]["value"]: rack["site"]["properties"]["source"] for rack in racks} == expected


async def test_the_sources_of_a_page_have_a_display_label_at_a_time_before_an_upgrade_stored_it(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
) -> None:
    registry.schema.register_schema(
        schema=_get_importer_schema(
            human_friendly_id=None, display_label="{{ name__value }} in {{ site__name__value }}"
        ),
        branch=default_branch.name,
    )
    await _create_racks_with_sources(db=db)
    before_upgrade = Timestamp()
    await db.execute_query(
        query="""
        MATCH (:TestImporter)-[r:HAS_ATTRIBUTE]->(:Attribute {name: "display_label"})
        SET r.from = $upgraded_at
        """,
        params={"upgraded_at": Timestamp().to_string()},
    )

    data = await _execute(
        db=db,
        branch=default_branch,
        at=before_upgrade,
        query="""
        query {
            TestRack { edges { node { name { value } site { properties { source { display_label } } } } } }
        }
        """,
    )

    assert {
        edge["node"]["name"]["value"]: edge["node"]["site"]["properties"]["source"]
        for edge in data["TestRack"]["edges"]
    } == {
        f"{importer_name}-{rack_number}": {"display_label": f"{importer_name} in paris"}
        for importer_name in ("first", "second", "third")
        for rack_number in (1, 2)
    }
