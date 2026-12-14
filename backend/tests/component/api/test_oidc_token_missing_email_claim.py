from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

import httpx
import pytest
from fastapi import FastAPI, Request, Response

from infrahub import config
from infrahub.api import oidc
from infrahub.auth.auth import SSOStateCache
from infrahub.config import SecurityOIDCSettings
from infrahub.core.constants import InfrahubKind
from infrahub.core.manager import NodeManager
from infrahub.services import InfrahubServices
from tests.adapters.cache import MemoryCache
from tests.adapters.http import MemoryHTTP

if TYPE_CHECKING:
    from collections.abc import Iterator

    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

PROVIDER_NAME = "provider1"
STATE = "state-1234"
AUTHORIZATION_CODE = "authorization-code-5678"
USER_INFO_WITHOUT_EMAIL: dict[str, Any] = {
    "sub": "sub-no-email-001",
    "name": "Avery NoMail",
}
TOKEN_RESPONSE: dict[str, Any] = {
    "access_token": "secret-access-token",
    "token_type": "Bearer",
    "expires_in": 600,
}

OIDC_PROVIDER = SecurityOIDCSettings(
    client_id="infrahub-client",
    discovery_url="https://oidc.example.com/.well-known/openid-configuration",
)
OIDC_DISCOVERY: dict[str, Any] = {
    "issuer": "https://oidc.example.com",
    "authorization_endpoint": "https://oidc.example.com/auth",
    "token_endpoint": "https://oidc.example.com/token",
    "userinfo_endpoint": "https://oidc.example.com/userinfo",
    "jwks_uri": "https://oidc.example.com/certs",
    "response_types_supported": ["code"],
    "subject_types_supported": ["public"],
    "id_token_signing_alg_values_supported": ["RS256"],
}


def _json_response(body: dict[str, Any]) -> httpx.Response:
    return httpx.Response(status_code=200, content=json.dumps(body))


async def _service_with_state(memory_http: MemoryHTTP) -> InfrahubServices:
    cache = MemoryCache()
    await cache.set(
        key=f"security:oidc:provider:{PROVIDER_NAME}:state:{STATE}",
        value=SSOStateCache(final_url="/").model_dump_json(),
    )
    return await InfrahubServices.new(cache=cache, http=memory_http)


def _token_request(service: InfrahubServices) -> Request:
    app = FastAPI()
    app.state.service = service
    return Request(
        scope={
            "type": "http",
            "app": app,
            "method": "GET",
            "scheme": "http",
            "server": ("testserver", 80),
            "root_path": "",
            "path": f"/api/oidc/{PROVIDER_NAME}/token",
            "query_string": b"",
            "headers": [],
        }
    )


@pytest.fixture
def oidc_provider() -> Iterator[None]:
    settings = config.SETTINGS.security._oidc_settings
    original = dict(settings)
    settings[PROVIDER_NAME] = OIDC_PROVIDER
    yield
    settings.clear()
    settings.update(original)


async def test_oidc_token_exchange_succeeds_when_userinfo_omits_email(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    oidc_provider: None,
) -> None:
    """Entra ID omits the `email` claim for accounts without a `mail` attribute; sign-in must still succeed."""
    memory_http = MemoryHTTP()
    memory_http.add_get_response(url=OIDC_PROVIDER.discovery_url, response=_json_response(OIDC_DISCOVERY))
    memory_http.add_post_response(url=OIDC_DISCOVERY["token_endpoint"], response=_json_response(TOKEN_RESPONSE))
    memory_http.add_get_response(
        url=OIDC_DISCOVERY["userinfo_endpoint"], response=_json_response(USER_INFO_WITHOUT_EMAIL)
    )
    service = await _service_with_state(memory_http=memory_http)

    result = await oidc.token(
        request=_token_request(service=service),
        response=Response(),
        provider_name=PROVIDER_NAME,
        state=STATE,
        code=AUTHORIZATION_CODE,
        db=db,
    )

    assert result.access_token
    (account,) = await NodeManager.query(
        db=db, schema=InfrahubKind.ACCOUNT, filters={"name__value": USER_INFO_WITHOUT_EMAIL["name"]}
    )
    assert account.name.value == USER_INFO_WITHOUT_EMAIL["name"]
