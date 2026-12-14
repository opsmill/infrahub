from __future__ import annotations

from typing import TYPE_CHECKING, Any

from infrahub_sdk import Config, InfrahubClient

from infrahub.checks.branch_schema import client_branch_has_check_instances
from tests.helpers.schema.core_api import load_core_node_schema_api

if TYPE_CHECKING:
    from pytest_httpx import HTTPXMock

ADDRESS = "http://mock"
SCHEMA_URL = f"{ADDRESS}/api/schema?branch=feature"


def _schema_response(*kinds: str) -> dict[str, Any]:
    return {
        "main": "schema-hash",
        "nodes": [load_core_node_schema_api(kind).model_dump(mode="json") for kind in kinds],
    }


async def test_a_rebased_branch_has_check_instances(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(
        method="GET", url=SCHEMA_URL, json=_schema_response("CoreCheckDefinition", "CoreCheckInstance")
    )
    client = InfrahubClient(config=Config(address=ADDRESS))

    assert await client_branch_has_check_instances(client=client, branch_name="feature") is True


async def test_a_branch_that_is_not_rebased_has_no_check_instances(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(method="GET", url=SCHEMA_URL, json=_schema_response("CoreCheckDefinition"))
    client = InfrahubClient(config=Config(address=ADDRESS))

    assert await client_branch_has_check_instances(client=client, branch_name="feature") is False


async def test_a_cached_schema_without_the_kind_is_fetched_again(httpx_mock: HTTPXMock) -> None:
    """A branch rebased after the client cached its schema is seen as rebased."""
    httpx_mock.add_response(method="GET", url=SCHEMA_URL, json=_schema_response("CoreCheckDefinition"))
    httpx_mock.add_response(
        method="GET", url=SCHEMA_URL, json=_schema_response("CoreCheckDefinition", "CoreCheckInstance")
    )
    client = InfrahubClient(config=Config(address=ADDRESS))
    await client.schema.all(branch="feature")

    assert await client_branch_has_check_instances(client=client, branch_name="feature") is True
    assert len(httpx_mock.get_requests()) == 2
