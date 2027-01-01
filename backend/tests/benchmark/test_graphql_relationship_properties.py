"""Benchmarks of the relationships of a page of nodes: their properties, their sources and their deleted peers."""

from collections.abc import Callable
from typing import Any

import pytest

from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.constants import InfrahubKind
from infrahub.core.node import Node
from infrahub.core.schema import SchemaRoot
from infrahub.database import InfrahubDatabase
from tests.benchmark.conftest import reset_database

DEVICE_COUNT = 5
ACCOUNT_COUNT = 4
PAGE_SIZE = 20


async def _create(db: InfrahubDatabase, branch: Branch, kind: str, **values: Any) -> str:
    node = await Node.init(db=db, schema=kind, branch=branch)
    await node.new(db=db, **values)
    await node.save(db=db)
    return node.get_id()


@pytest.fixture(scope="module")
async def benchmark_branch(db: InfrahubDatabase) -> Branch:
    """Create a page of interfaces.

    The relationship to their device has an account as source. The relationship to their site has an importer as source,
    whose HFID is not stored and uses the name of a peer. Every second interface leads to the same deleted device.
    """
    branch = await reset_database(db=db)
    schema_branch = registry.schema.get_schema_branch(name=branch.name)
    schema_branch.load_schema(
        schema=SchemaRoot(
            nodes=[
                {
                    "name": "Device",
                    "namespace": "Test",
                    "human_friendly_id": ["name__value"],
                    "attributes": [{"name": "name", "kind": "Text", "unique": True}],
                },
                {
                    "name": "Interface",
                    "namespace": "Test",
                    "attributes": [{"name": "name", "kind": "Text"}],
                    "relationships": [
                        {"name": "device", "peer": "TestDevice", "cardinality": "one"},
                        {"name": "site", "peer": "TestSite", "cardinality": "one"},
                        {
                            "name": "former_device",
                            "peer": "TestDevice",
                            "identifier": "interface__former_device",
                            "cardinality": "one",
                            "optional": True,
                        },
                    ],
                },
                {
                    "name": "Site",
                    "namespace": "Test",
                    "attributes": [{"name": "name", "kind": "Text", "unique": True}],
                },
                {
                    "name": "Importer",
                    "namespace": "Test",
                    "inherit_from": [InfrahubKind.LINEAGESOURCE],
                    "human_friendly_id": ["name__value", "site__name__value"],
                    "attributes": [{"name": "name", "kind": "Text"}],
                    "relationships": [{"name": "site", "peer": "TestSite", "cardinality": "one", "optional": False}],
                },
            ]
        )
    )
    schema_branch.process()
    branch.update_schema_hash()
    await branch.save(db=db)

    device_ids = [
        await _create(db=db, branch=branch, kind="TestDevice", name=f"device-{index}") for index in range(DEVICE_COUNT)
    ]
    account_ids = [
        await _create(db=db, branch=branch, kind=InfrahubKind.ACCOUNT, name=f"account-{index}", password="infrahub")
        for index in range(ACCOUNT_COUNT)
    ]
    site_id = await _create(db=db, branch=branch, kind="TestSite", name="paris")
    deleted_device_id = await _create(db=db, branch=branch, kind="TestDevice", name="deleted")
    for index in range(PAGE_SIZE):
        importer_id = await _create(
            db=db, branch=branch, kind="TestImporter", name=f"importer-{index}", site={"id": site_id}
        )
        await _create(
            db=db,
            branch=branch,
            kind="TestInterface",
            name=f"interface-{index}",
            device={
                "id": device_ids[index % DEVICE_COUNT],
                "_relation__source": account_ids[index % ACCOUNT_COUNT],
            },
            site={"id": site_id, "_relation__source": importer_id},
            former_device={"id": deleted_device_id} if index % 2 else None,
        )
    await db.execute_query(
        query="""
        MATCH (:TestImporter)-[r:HAS_ATTRIBUTE]->(:Attribute {name: "human_friendly_id"})
        DELETE r
        """
    )
    await db.execute_query(
        query="""
        MATCH (:TestDevice {uuid: $device_id})-[r:IS_PART_OF]->(:Root)
        SET r.status = "deleted"
        """,
        params={"device_id": deleted_device_id},
    )
    return branch


def test_page_with_relationship_properties(run_graphql: Callable[..., Any]) -> None:
    query = """
    query {
        TestInterface {
            edges {
                node {
                    id
                    device {
                        node { id display_label }
                        properties {
                            is_protected
                            updated_at
                            source { id display_label }
                            owner { id }
                        }
                    }
                }
            }
        }
    }
    """

    def check(data: dict[str, Any]) -> None:
        properties = [edge["node"]["device"]["properties"] for edge in data["TestInterface"]["edges"]]
        assert len(properties) == PAGE_SIZE
        assert len({values["source"]["display_label"] for values in properties}) == ACCOUNT_COUNT
        assert all(values["owner"] is None for values in properties)

    run_graphql(source=query, check=check, new_context=True)


def test_page_with_sources_without_a_stored_hfid(run_graphql: Callable[..., Any]) -> None:
    query = """
    query {
        TestInterface {
            edges { node { id site { node { id } properties { source { hfid } } } } }
        }
    }
    """

    def check(data: dict[str, Any]) -> None:
        hfids = [edge["node"]["site"]["properties"]["source"]["hfid"] for edge in data["TestInterface"]["edges"]]
        assert sorted(hfids) == sorted([f"importer-{index}", "paris"] for index in range(PAGE_SIZE))

    run_graphql(source=query, check=check, new_context=True)


def test_page_that_shares_a_deleted_peer(run_graphql: Callable[..., Any]) -> None:
    query = """
    query {
        TestInterface {
            edges { node { id former_device { node { id } properties { updated_at } } } }
        }
    }
    """

    def check(data: dict[str, Any]) -> None:
        interfaces = [edge["node"] for edge in data["TestInterface"]["edges"]]
        assert len(interfaces) == PAGE_SIZE
        assert interfaces.count(None) == PAGE_SIZE // 2

    run_graphql(source=query, check=check, new_context=True, expected_errors=PAGE_SIZE // 2)
