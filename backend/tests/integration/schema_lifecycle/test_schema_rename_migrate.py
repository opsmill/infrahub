from __future__ import annotations

import copy
import uuid
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core import registry
from infrahub.core.migrations.graph.m086_add_schema_migrate_attr import Migration086
from infrahub.core.migrations.shared import MigrationInput
from infrahub.core.schema.migrate_entry import ElementMigrateEntry, KindMigrateEntry
from infrahub.database.validation import verify_graph

from .shared import TestSchemaLifecycleBase

if TYPE_CHECKING:
    from infrahub_sdk import InfrahubClient

    from infrahub.database import InfrahubDatabase

SCHEMA_KINDS = ["SchemaNode", "SchemaGeneric", "SchemaAttribute", "SchemaRelationship"]

REMOVE_MIGRATE_ATTRIBUTES = """
MATCH (holder:Node)-[:HAS_ATTRIBUTE]->(attr:Attribute {name: "migrate"})
WHERE holder.kind IN $kinds
DETACH DELETE attr
"""

COUNT_MIGRATE_ATTRIBUTES = """
MATCH (:Root)<-[r_root:IS_PART_OF]-(holder:Node)
WHERE holder.kind IN $kinds AND r_root.status = "active" AND r_root.to IS NULL
OPTIONAL MATCH (holder)-[r_attr:HAS_ATTRIBUTE]->(attr:Attribute {name: "migrate"})
WHERE r_attr.status = "active" AND r_attr.to IS NULL
RETURN holder.kind AS kind, count(DISTINCT holder) AS holders, count(DISTINCT attr) AS migrate_attributes
"""

QUERY_DOGS = """
query {
  TestingDog {
    edges {
      node {
        id
        name { value }
        breed { value }
        owner { node { id } }
      }
    }
  }
}
"""


async def count_migrate_attributes(db: InfrahubDatabase) -> dict[str, tuple[int, int]]:
    results = await db.execute_query(query=COUNT_MIGRATE_ATTRIBUTES, params={"kinds": SCHEMA_KINDS})
    return {result.get("kind"): (result.get("holders"), result.get("migrate_attributes")) for result in results}


class TestSchemaMigrateAttributeUpgrade(TestSchemaLifecycleBase):
    @pytest.fixture(scope="class")
    def schema_pets(self) -> dict[str, Any]:
        return {
            "version": "1.0",
            "generics": [
                {
                    "name": "Animal",
                    "namespace": "Testing",
                    "attributes": [{"name": "name", "kind": "Text", "unique": True}],
                    "relationships": [
                        {"name": "owner", "peer": "TestingOwner", "cardinality": "one", "optional": True}
                    ],
                }
            ],
            "nodes": [
                {
                    "name": "Dog",
                    "namespace": "Testing",
                    "inherit_from": ["TestingAnimal"],
                    "attributes": [{"name": "breed", "kind": "Text", "optional": True}],
                },
                {
                    "name": "Owner",
                    "namespace": "Testing",
                    "attributes": [{"name": "name", "kind": "Text", "unique": True}],
                },
            ],
        }

    @pytest.fixture(scope="class")
    def schema_pets_with_migrate(self, schema_pets: dict[str, Any]) -> dict[str, Any]:
        schema = copy.deepcopy(schema_pets)
        animal = schema["generics"][0]
        animal["migrate"] = [{"name": "Pet"}]
        animal["attributes"][0]["migrate"] = [{"name": "nickname"}, {"name": "label"}]
        animal["relationships"][0]["migrate"] = [{"name": "keeper"}]
        dog = schema["nodes"][0]
        dog["migrate"] = [{"namespace": "Animal", "name": "Hound"}]
        dog["attributes"][0]["migrate"] = [{"name": "race"}]
        return schema

    async def test_step_01_load_schema_and_data(self, client: InfrahubClient, schema_pets: dict[str, Any]) -> None:
        response = await client.schema.load(schemas=[schema_pets])
        assert not response.errors

        owner = await client.create(kind="TestingOwner", name="Alice")
        await owner.save()
        dog = await client.create(kind="TestingDog", name="Rex", breed="Beagle", owner=owner.id)
        await dog.save()

    async def test_step_02_migration_adds_migrate_to_stored_schema(
        self, db: InfrahubDatabase, client: InfrahubClient
    ) -> None:
        dogs_before = await client.execute_graphql(query=QUERY_DOGS)

        await db.execute_query(query=REMOVE_MIGRATE_ATTRIBUTES, params={"kinds": SCHEMA_KINDS})
        counts_before = await count_migrate_attributes(db=db)
        assert set(counts_before) == set(SCHEMA_KINDS)
        assert all(holders > 0 for holders, _ in counts_before.values())
        assert {kind: migrate for kind, (_, migrate) in counts_before.items()} == dict.fromkeys(SCHEMA_KINDS, 0)

        result = await Migration086.init().execute(migration_input=MigrationInput(db=db))
        assert not result.errors

        counts_after = await count_migrate_attributes(db=db)
        assert counts_after == {kind: (holders, holders) for kind, (holders, _) in counts_before.items()}

        stored_schema = await registry.schema.load_schema_from_db(db=db, branch=registry.default_branch)
        animal = stored_schema.get_generic(name="TestingAnimal")
        dog = stored_schema.get_node(name="TestingDog")
        assert animal.migrate is None
        assert animal.get_attribute(name="name").migrate is None
        assert animal.get_relationship(name="owner").migrate is None
        assert dog.migrate is None
        assert dog.get_attribute(name="breed").migrate is None

        dogs_after = await client.execute_graphql(query=QUERY_DOGS)
        assert dogs_after == dogs_before
        assert [edge["node"]["name"]["value"] for edge in dogs_after["TestingDog"]["edges"]] == ["Rex"]

    async def test_step_03_load_schema_with_migrate(
        self, db: InfrahubDatabase, client: InfrahubClient, schema_pets_with_migrate: dict[str, Any]
    ) -> None:
        response = await client.schema.load(schemas=[schema_pets_with_migrate])
        assert not response.errors

        stored_schema = await registry.schema.load_schema_from_db(db=db, branch=registry.default_branch)
        animal = stored_schema.get_generic(name="TestingAnimal")
        dog = stored_schema.get_node(name="TestingDog")
        assert animal.migrate == [KindMigrateEntry(name="Pet")]
        assert sorted(animal.get_attribute(name="name").migrate or []) == [
            ElementMigrateEntry(name="label"),
            ElementMigrateEntry(name="nickname"),
        ]
        assert animal.get_relationship(name="owner").migrate == [ElementMigrateEntry(name="keeper")]
        assert dog.migrate == [KindMigrateEntry(namespace="Animal", name="Hound")]
        assert dog.get_attribute(name="breed").migrate == [ElementMigrateEntry(name="race")]

    async def test_final_validate(self, db: InfrahubDatabase) -> None:
        await verify_graph(db=db)


INFRA_DEVICE_KIND = "InfraDevice"
DCIM_DEVICE_KIND = "DcimDevice"
ID_AND_MIGRATE_ERROR = f"{DCIM_DEVICE_KIND}: 'id' and 'migrate' are both set, remove 'id'"


def _infra_device_schema() -> dict[str, Any]:
    return {
        "version": "1.0",
        "nodes": [
            {
                "name": "Device",
                "namespace": "Infra",
                "attributes": [{"name": "name", "kind": "Text", "unique": True}],
            }
        ],
    }


def _dcim_device_schema(node_id: str | None = None) -> dict[str, Any]:
    node: dict[str, Any] = {
        "name": "Device",
        "namespace": "Dcim",
        "migrate": [{"namespace": "Infra"}],
        "attributes": [{"name": "hostname", "kind": "Text", "unique": True, "migrate": [{"name": "name"}]}],
    }
    if node_id is not None:
        node["id"] = node_id
    return {"version": "1.0", "nodes": [node]}


def _main_hash() -> str:
    return registry.schema.get_schema_branch(name=registry.default_branch).get_hash()


class TestSchemaMigrateWithCopiedId(TestSchemaLifecycleBase):
    @pytest.fixture(scope="class")
    async def infra_device_loaded(self, client: InfrahubClient) -> None:
        response = await client.schema.load(schemas=[_infra_device_schema()])
        assert not response.errors

    @pytest.mark.parametrize("endpoint", ["check", "load"])
    async def test_migrate_with_an_id_from_another_instance_is_refused(
        self, client: InfrahubClient, infra_device_loaded: None, endpoint: str
    ) -> None:
        hash_before = _main_hash()

        response = await client._post(
            url=f"{client.address}/api/schema/{endpoint}?branch={registry.default_branch}",
            payload={"schemas": [_dcim_device_schema(node_id=str(uuid.uuid4()))]},
        )

        assert response.status_code == 422
        assert response.json() == {
            "data": None,
            "errors": [{"message": ID_AND_MIGRATE_ERROR, "extensions": {"code": 422}}],
        }
        assert _main_hash() == hash_before
        schema_branch = registry.schema.get_schema_branch(name=registry.default_branch)
        assert schema_branch.has(name=INFRA_DEVICE_KIND)
        assert not schema_branch.has(name=DCIM_DEVICE_KIND)

    async def test_final_validate(self, db: InfrahubDatabase) -> None:
        await verify_graph(db=db)


class TestSchemaMigrateRenameWarnings(TestSchemaLifecycleBase):
    @pytest.fixture(scope="class")
    async def infra_device_loaded(self, client: InfrahubClient) -> None:
        response = await client.schema.load(schemas=[_infra_device_schema()])
        assert not response.errors

    @pytest.fixture(scope="class")
    def renamed_warnings(self) -> list[dict[str, Any]]:
        return [
            {
                "type": "renamed",
                "kinds": [{"kind": DCIM_DEVICE_KIND, "field": None}],
                "message": f"Renamed from '{INFRA_DEVICE_KIND}' through 'migrate'",
            },
            {
                "type": "renamed",
                "kinds": [{"kind": DCIM_DEVICE_KIND, "field": "hostname"}],
                "message": "Renamed from 'name' through 'migrate'",
            },
        ]

    async def test_step_01_check_reports_the_renames_and_the_migrate_diff(
        self, client: InfrahubClient, infra_device_loaded: None, renamed_warnings: list[dict[str, Any]]
    ) -> None:
        is_valid, body = await client.schema.check(schemas=[_dcim_device_schema()])

        assert is_valid is True
        assert body is not None
        assert body["warnings"] == renamed_warnings
        node_diff = body["diff"]["changed"][DCIM_DEVICE_KIND]
        assert "migrate" in node_diff["changed"]
        assert node_diff["changed"]["attributes"]["changed"]["hostname"]["changed"] == {"migrate": None, "name": None}
        assert body["diff"]["added"] == {}
        assert body["diff"]["removed"] == {}

    async def test_step_02_load_reports_the_same_renames(
        self, client: InfrahubClient, infra_device_loaded: None, renamed_warnings: list[dict[str, Any]]
    ) -> None:
        infra_device_id = registry.schema.get(name=INFRA_DEVICE_KIND).get_id()

        response = await client.schema.load(schemas=[_dcim_device_schema()])

        assert not response.errors
        assert [warning.model_dump(mode="json") for warning in response.warnings] == renamed_warnings
        schema_branch = registry.schema.get_schema_branch(name=registry.default_branch)
        assert not schema_branch.has(name=INFRA_DEVICE_KIND)
        dcim_device = schema_branch.get(name=DCIM_DEVICE_KIND, duplicate=False)
        assert dcim_device.get_id() == infra_device_id
        assert dcim_device.migrate == [KindMigrateEntry(namespace="Infra")]
        assert dcim_device.get_attribute(name="hostname").migrate == [ElementMigrateEntry(name="name")]

    async def test_final_validate(self, db: InfrahubDatabase) -> None:
        await verify_graph(db=db)
