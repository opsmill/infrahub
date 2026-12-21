from __future__ import annotations

import copy
from typing import TYPE_CHECKING, Any

from infrahub.core import registry
from infrahub.core.migrations.graph.m087_add_schema_container_attrs import Migration087
from infrahub.core.migrations.shared import MigrationInput
from infrahub.database.validation import verify_graph
from tests.helpers.schema.lag_interface import LAG_SCHEMA

from .shared import TestSchemaLifecycleBase

if TYPE_CHECKING:
    from infrahub_sdk import InfrahubClient

    from infrahub.database import InfrahubDatabase

ATTRIBUTE_NAME_BY_KIND = {
    "SchemaNode": "containers",
    "SchemaGeneric": "containers",
    "SchemaAttribute": "container",
    "SchemaRelationship": "container",
}
SCHEMA_KINDS = list(ATTRIBUTE_NAME_BY_KIND)

REMOVE_CONTAINER_ATTRIBUTES = """
MATCH (holder:Node)-[:HAS_ATTRIBUTE]->(attr:Attribute)
WHERE holder.kind IN $kinds AND attr.name IN ["containers", "container"]
DETACH DELETE attr
"""

COUNT_CONTAINER_ATTRIBUTES = """
MATCH (:Root)<-[r_root:IS_PART_OF]-(holder:Node)
WHERE holder.kind IN $kinds AND r_root.status = "active" AND r_root.to IS NULL
OPTIONAL MATCH (holder)-[r_attr:HAS_ATTRIBUTE]->(attr:Attribute)
WHERE attr.name = $attribute_names[holder.kind] AND r_attr.status = "active" AND r_attr.to IS NULL
RETURN holder.kind AS kind, count(DISTINCT holder) AS holders, count(DISTINCT attr) AS container_attributes
"""

QUERY_LAG_INTERFACES = """
query {
  InfraLagInterfaceL2 {
    edges {
      node {
        id
        name { value }
        lacp_rate { value }
      }
    }
  }
}
"""

L2_KIND = "InfraLagInterfaceL2"
GENERIC_KIND = "InfraLagInterface"


async def count_container_attributes(db: InfrahubDatabase) -> dict[str, tuple[int, int]]:
    results = await db.execute_query(
        query=COUNT_CONTAINER_ATTRIBUTES, params={"kinds": SCHEMA_KINDS, "attribute_names": ATTRIBUTE_NAME_BY_KIND}
    )
    return {result.get("kind"): (result.get("holders"), result.get("container_attributes")) for result in results}


def _without_containers(schema: dict[str, Any]) -> dict[str, Any]:
    stripped = copy.deepcopy(schema)
    for node in [*stripped["generics"], *stripped["nodes"]]:
        node.pop("containers", None)
        for field in [*node.get("attributes", []), *node.get("relationships", [])]:
            field.pop("container", None)
    return stripped


class TestSchemaContainersAttributeUpgrade(TestSchemaLifecycleBase):
    async def test_step_01_load_schema_and_data(self, client: InfrahubClient) -> None:
        response = await client.schema.load(schemas=[_without_containers(LAG_SCHEMA)])
        assert not response.errors

        lag = await client.create(kind=L2_KIND, name="ae0", lacp_rate="fast")
        await lag.save()

    async def test_step_02_migration_adds_containers_to_stored_schema(
        self, db: InfrahubDatabase, client: InfrahubClient
    ) -> None:
        lags_before = await client.execute_graphql(query=QUERY_LAG_INTERFACES)

        await db.execute_query(query=REMOVE_CONTAINER_ATTRIBUTES, params={"kinds": SCHEMA_KINDS})
        counts_before = await count_container_attributes(db=db)
        assert set(counts_before) == set(SCHEMA_KINDS)
        assert all(holders > 0 for holders, _ in counts_before.values())
        assert {kind: attributes for kind, (_, attributes) in counts_before.items()} == dict.fromkeys(SCHEMA_KINDS, 0)

        result = await Migration087.init().execute(migration_input=MigrationInput(db=db))
        assert not result.errors

        counts_after = await count_container_attributes(db=db)
        assert counts_after == {kind: (holders, holders) for kind, (holders, _) in counts_before.items()}

        second_run = await Migration087.init().execute(migration_input=MigrationInput(db=db))
        assert second_run.errors == []
        assert await count_container_attributes(db=db) == counts_after

        stored_schema = await registry.schema.load_schema_from_db(db=db, branch=registry.default_branch)
        generic = stored_schema.get_generic(name=GENERIC_KIND)
        l2 = stored_schema.get_node(name=L2_KIND)
        assert generic.containers == []
        assert generic.get_attribute(name="lacp_rate").container is None
        assert generic.get_relationship(name="sub_interfaces").container is None
        assert l2.containers == []

        lags_after = await client.execute_graphql(query=QUERY_LAG_INTERFACES)
        assert lags_after == lags_before
        assert [edge["node"]["name"]["value"] for edge in lags_after[L2_KIND]["edges"]] == ["ae0"]

    async def test_step_03_load_schema_with_containers(self, db: InfrahubDatabase, client: InfrahubClient) -> None:
        response = await client.schema.load(schemas=[copy.deepcopy(LAG_SCHEMA)])
        assert not response.errors

        stored_schema = await registry.schema.load_schema_from_db(db=db, branch=registry.default_branch)
        generic = stored_schema.get_generic(name=GENERIC_KIND)
        l3 = stored_schema.get_node(name="InfraLagInterfaceL3")
        assert [container.name for container in generic.containers] == ["lacp", "layer2", "layer3"]
        assert generic.get_attribute(name="lacp_rate").container == "lacp"
        assert generic.get_relationship(name="sub_interfaces").container == "layer2"
        assert [container.label for container in l3.containers if not container.inherited] == ["Layer 3 (routed)"]

    async def test_final_validate(self, db: InfrahubDatabase) -> None:
        await verify_graph(db=db)
