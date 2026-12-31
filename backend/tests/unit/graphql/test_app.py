from __future__ import annotations

import asyncio
import time
from typing import TYPE_CHECKING

import pytest
from neo4j import AsyncGraphDatabase
from starlette.requests import Request

from infrahub import config
from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.core.branch import Branch
from infrahub.database import InfrahubDatabase
from infrahub.graphql.api.dependencies import build_graphql_query_permission_checker
from infrahub.graphql.app import InfrahubGraphQLApp

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from starlette.responses import JSONResponse

RESPONSE_DELAY_SECONDS = 1


@pytest.fixture
async def unreachable_db() -> AsyncGenerator[InfrahubDatabase]:
    async with AsyncGraphDatabase.driver("bolt://unreachable.invalid:7687") as driver:
        yield InfrahubDatabase(driver=driver)


async def test_response_delay_does_not_hold_up_other_work(
    unreachable_db: InfrahubDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(config.SETTINGS.miscellaneous, "response_delay", RESPONSE_DELAY_SECONDS)
    app = InfrahubGraphQLApp(permission_checker=build_graphql_query_permission_checker())
    finished: list[str] = []

    async def send_delayed_request() -> JSONResponse:
        # Without a content type the request is rejected right after the delay, before it reaches the database.
        response = await app._handle_http_request(
            request=Request(scope={"type": "http", "method": "POST", "headers": []}),
            db=unreachable_db,
            branch=Branch(name="main"),
            account_session=AccountSession(account_id="user-1", auth_type=AuthType.JWT),
        )
        finished.append("delayed request")
        return response

    async def do_other_work() -> None:
        finished.append("other work")

    started_at = time.monotonic()
    response, _ = await asyncio.gather(send_delayed_request(), do_other_work())
    elapsed_seconds = time.monotonic() - started_at

    assert finished == ["other work", "delayed request"]
    assert elapsed_seconds >= RESPONSE_DELAY_SECONDS
    assert response.status_code == 400
