"""Benchmark of the properties of the relationships of a page of nodes, when each relationship has a source and an owner."""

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
    """Create a page of interfaces, whose relationship to their device has one account as source and another as owner."""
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
                    "relationships": [{"name": "device", "peer": "TestDevice", "cardinality": "one"}],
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
    for index in range(PAGE_SIZE):
        await _create(
            db=db,
            branch=branch,
            kind="TestInterface",
            name=f"interface-{index}",
            device={
                "id": device_ids[index % DEVICE_COUNT],
                "_relation__source": account_ids[index % ACCOUNT_COUNT],
                "_relation__owner": account_ids[(index + 1) % ACCOUNT_COUNT],
            },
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
                            owner { id display_label }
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
        assert len({values["owner"]["display_label"] for values in properties}) == ACCOUNT_COUNT

    run_graphql(source=query, check=check, new_context=True)
