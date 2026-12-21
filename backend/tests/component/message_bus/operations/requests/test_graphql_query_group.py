import uuid
from unittest.mock import patch

import pytest
import ujson
from fast_depends import Provider
from infrahub_sdk import Config, InfrahubClient
from pytest_httpx import HTTPXMock

from infrahub.database import InfrahubDatabase
from infrahub.groups.models import RequestGraphQLQueryGroupUpdate
from infrahub.groups.tasks import update_graphql_query_group
from infrahub.workers.dependencies import build_client
from tests.conftest import TestHelper
from tests.helpers.dependency_override import override_dependency


@pytest.fixture
async def mock_schema_query_02(helper: TestHelper, httpx_mock: HTTPXMock) -> HTTPXMock:
    response_text = (helper.get_fixtures_dir() / "schemas" / "schema_02.json").read_text(encoding="UTF-8")

    httpx_mock.add_response(method="GET", url="http://mock/api/schema?branch=main", json=ujson.loads(response_text))
    return httpx_mock


async def test_graphql_group_update(
    db: InfrahubDatabase, httpx_mock: HTTPXMock, mock_schema_query_02: HTTPXMock, dependency_provider: Provider
) -> None:
    with override_dependency(
        build_client,
        lambda: InfrahubClient(config=Config(address="http://mock", insert_tracker=True)),
        dependency_provider=dependency_provider,
    ):
        q1 = str(uuid.uuid4())
        p1 = str(uuid.uuid4())
        p2 = str(uuid.uuid4())
        c1 = str(uuid.uuid4())
        c2 = str(uuid.uuid4())
        c3 = str(uuid.uuid4())
        r1 = str(uuid.uuid4())

        model = RequestGraphQLQueryGroupUpdate(
            query_id=q1,
            query_name="query01",
            branch="main",
            related_node_ids={p1, p2, c1, c2, c3},
            subscribers={r1},
            params={"name": "John"},
        )

        with patch("infrahub.groups.tasks.add_tags"):
            # add_branch_tag requires a prefect client, ie it does not work with WorkflowLocal
            relationship_input = {
                "data": {"relationship_input": {"inputFields": [{"name": "members", "type": {"kind": "LIST"}}]}}
            }
            httpx_mock.add_response(
                method="POST",
                json=relationship_input,
                match_headers={"X-Infrahub-Tracker": "query-relationship-input"},
            )

            response1 = {
                "data": {
                    "CoreGraphQLQueryGroupUpsert": {
                        "ok": True,
                        "object": {"id": "957aea37-4510-4386-916f-3febd6665ae6"},
                    }
                }
            }

            httpx_mock.add_response(
                method="POST",
                json=response1,
                match_headers={"X-Infrahub-Tracker": "mutation-coregraphqlquerygroup-upsert"},
            )

            response2 = {"data": {"RelationshipAdd": {"ok": True}}}
            httpx_mock.add_response(
                method="POST",
                json=response2,
                match_headers={"X-Infrahub-Tracker": "mutation-relationshipadd"},
            )

            await update_graphql_query_group.fn(model=model)
