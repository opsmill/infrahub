from collections.abc import Callable, Generator
from dataclasses import dataclass
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from infrahub import config
from infrahub.api import internal
from infrahub.core.branch import Branch
from infrahub.core.node import Node
from infrahub.core.preferences.constants import GLOBAL_OWNER_ID
from infrahub.core.preferences.models import Preference
from infrahub.core.preferences.repository import PreferenceRepository
from infrahub.database import InfrahubDatabase
from infrahub.instance_identity import InstanceColor
from infrahub.license.models import Banner, BannerAudience, BannerLink, LicenseStatus, LicenseValidity
from infrahub.license.service import LicenseService
from infrahub.message_bus.messages import RefreshSettingsResponseDelay
from infrahub.message_bus.operations.refresh import settings as refresh_settings
from tests.adapters.license import FailingLicenseService, RecordingLicenseService
from tests.adapters.message_bus import BusRecorder
from tests.helpers.fixtures import get_fixtures_dir


async def test_config_endpoint(
    db: InfrahubDatabase,
    client: TestClient,
    client_headers: dict[str, str],
    default_branch: Branch,
    register_core_models_schema: None,
    use_license_service: Callable[[LicenseService], None],
) -> None:
    use_license_service(RecordingLicenseService(status=EVALUATION_ENDED_STATUS))
    with client:
        response = client.get("/api/config", headers=client_headers)

    assert response.status_code == 200
    assert response.json() is not None

    result: dict = response.json()

    assert sorted(result.keys()) == [
        "analytics",
        "experimental_features",
        "installation_type",
        "instance",
        "instance_defaults",
        "ldap",
        "logging",
        "main",
        "policy",
        "sso",
    ]
    assert "license" not in result


@pytest.mark.parametrize("allow_anonymous_access", [False, True])
async def test_config_endpoint_anonymous_account(
    db: InfrahubDatabase,
    client: TestClient,
    default_branch: Branch,
    register_core_models_schema: None,
    allow_anonymous_access: bool,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(config.SETTINGS.main, "allow_anonymous_access", allow_anonymous_access)

    with client:
        response = client.get("/api/config")

    assert response.status_code == 200
    assert response.json()["instance"] == {"label": None, "color": None}
    assert response.json()["instance_defaults"] == {"label": None, "color": None}
    assert await PreferenceRepository(db=db).get_all() == []


@dataclass
class DeploymentDefaultCase:
    name: str
    saved: Preference | None
    expected: dict[str, str | None]


DEPLOYMENT_DEFAULT_CASES: list[DeploymentDefaultCase] = [
    DeploymentDefaultCase(
        name="no_saved_row_serves_the_defaults",
        saved=None,
        expected={"label": "staging", "color": "AMBER"},
    ),
    DeploymentDefaultCase(
        name="saved_row_without_identity_serves_the_defaults",
        saved=Preference(owner_id=GLOBAL_OWNER_ID, timezone="UTC"),
        expected={"label": "staging", "color": "AMBER"},
    ),
    DeploymentDefaultCase(
        name="saved_values_override_the_defaults",
        saved=Preference(owner_id=GLOBAL_OWNER_ID, instance_label="us-east-1 PROD", instance_color=InstanceColor.RED),
        expected={"label": "us-east-1 PROD", "color": "RED"},
    ),
    DeploymentDefaultCase(
        name="saved_label_with_default_color",
        saved=Preference(owner_id=GLOBAL_OWNER_ID, instance_label="us-east-1 PROD"),
        expected={"label": "us-east-1 PROD", "color": "AMBER"},
    ),
    DeploymentDefaultCase(
        name="saved_color_with_default_label",
        saved=Preference(owner_id=GLOBAL_OWNER_ID, instance_color=InstanceColor.RED),
        expected={"label": "staging", "color": "RED"},
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in DEPLOYMENT_DEFAULT_CASES])
async def test_config_endpoint_resolves_each_identity_field_over_the_deployment_default(
    db: InfrahubDatabase,
    client: TestClient,
    default_branch: Branch,
    register_core_models_schema: None,
    monkeypatch: pytest.MonkeyPatch,
    case: DeploymentDefaultCase,
) -> None:
    monkeypatch.setattr(config.SETTINGS.instance, "label", "staging")
    monkeypatch.setattr(config.SETTINGS.instance, "color", InstanceColor.AMBER)
    if case.saved is not None:
        await PreferenceRepository(db=db).save(case.saved)

    with client:
        response = client.get("/api/config")

    assert response.status_code == 200
    assert response.json()["instance"] == case.expected
    assert response.json()["instance_defaults"] == {"label": "staging", "color": "AMBER"}


SET_INSTANCE_IDENTITY = """
mutation ($instance_label: String, $instance_color: InstanceColor) {
  InfrahubSetPreferences(scope: GLOBAL, instance_label: $instance_label, instance_color: $instance_color) {
    ok
  }
}
"""


async def test_config_endpoint_serves_the_deployment_defaults_again_after_a_reset(
    client: TestClient,
    admin_headers: dict[str, str],
    default_branch: Branch,
    register_core_models_schema: None,
    create_test_admin: Node,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(config.SETTINGS.instance, "label", "staging")
    monkeypatch.setattr(config.SETTINGS.instance, "color", InstanceColor.AMBER)

    with client:
        saved = client.post(
            "/graphql",
            json={"query": SET_INSTANCE_IDENTITY, "variables": {"instance_label": "PROD", "instance_color": "RED"}},
            headers=admin_headers,
        )
        while_saved = client.get("/api/config")
        reset = client.post(
            "/graphql",
            json={"query": SET_INSTANCE_IDENTITY, "variables": {"instance_label": None, "instance_color": None}},
            headers=admin_headers,
        )
        after_reset = client.get("/api/config")

    assert saved.json() == {"data": {"InfrahubSetPreferences": {"ok": True}}}
    assert while_saved.json()["instance"] == {"label": "PROD", "color": "RED"}
    assert reset.json() == {"data": {"InfrahubSetPreferences": {"ok": True}}}
    assert after_reset.json()["instance"] == {"label": "staging", "color": "AMBER"}


async def test_info_endpoint(
    db: InfrahubDatabase,
    client: TestClient,
    client_headers: dict[str, str],
    default_branch: Branch,
    register_core_models_schema: None,
) -> None:
    with client:
        response = client.get("/api/info", headers=client_headers)

    assert response.status_code == 200
    assert response.json() is not None

    result = response.json()

    assert sorted(result.keys()) == ["deployment_id", "license", "storage_encryption_enabled", "version"]
    assert result["storage_encryption_enabled"] is False
    assert result["license"] == {
        "status": "not_required",
        "kind": None,
        "label": None,
        "starts_at": None,
        "ends_at": None,
        "banner": {"audience": "none", "message": None, "link": None},
    }


EVALUATION_STARTS_AT = datetime(2026, 10, 1, tzinfo=UTC)
EVALUATION_ENDS_AT = datetime(2026, 10, 31, tzinfo=UTC)
NO_BANNER: dict[str, object] = {"audience": "none", "message": None, "link": None}
EVALUATION_ENDED_STATUS = LicenseStatus(
    status=LicenseValidity.INVALID,
    kind="evaluation",
    label="Evaluation ended",
    starts_at=EVALUATION_STARTS_AT,
    ends_at=EVALUATION_ENDS_AT,
    banner=Banner(
        audience=BannerAudience.ALL_USERS,
        message="The evaluation ended on {ends_at}.",
        link=BannerLink(label="Contact sales", href="https://example.com/contact"),
    ),
)
EVALUATION_ENDED_OBJECT: dict[str, object] = {
    "status": "invalid",
    "kind": "evaluation",
    "label": "Evaluation ended",
    "starts_at": "2026-10-01T00:00:00Z",
    "ends_at": "2026-10-31T00:00:00Z",
    "banner": {
        "audience": "all_users",
        "message": "The evaluation ended on {ends_at}.",
        "link": {"label": "Contact sales", "href": "https://example.com/contact"},
    },
}
UNKNOWN_OBJECT: dict[str, object] = {
    "status": "unknown",
    "kind": None,
    "label": None,
    "starts_at": None,
    "ends_at": None,
    "banner": NO_BANNER,
}


@dataclass
class LicenseObjectCase:
    name: str
    status: LicenseStatus
    expected: dict[str, object]


LICENSE_OBJECT_CASES: list[LicenseObjectCase] = [
    LicenseObjectCase(
        name="valid_without_details",
        status=LicenseStatus(status=LicenseValidity.VALID),
        expected={
            "status": "valid",
            "kind": None,
            "label": None,
            "starts_at": None,
            "ends_at": None,
            "banner": NO_BANNER,
        },
    ),
    LicenseObjectCase(
        name="valid_with_a_period",
        status=LicenseStatus(
            status=LicenseValidity.VALID,
            kind="evaluation",
            label="Evaluation",
            starts_at=EVALUATION_STARTS_AT,
            ends_at=EVALUATION_ENDS_AT,
        ),
        expected={
            "status": "valid",
            "kind": "evaluation",
            "label": "Evaluation",
            "starts_at": "2026-10-01T00:00:00Z",
            "ends_at": "2026-10-31T00:00:00Z",
            "banner": NO_BANNER,
        },
    ),
    LicenseObjectCase(name="invalid_with_a_banner", status=EVALUATION_ENDED_STATUS, expected=EVALUATION_ENDED_OBJECT),
    LicenseObjectCase(name="unknown", status=LicenseStatus(status=LicenseValidity.UNKNOWN), expected=UNKNOWN_OBJECT),
]


class TestInfoEndpointLicense:
    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in LICENSE_OBJECT_CASES])
    async def test_reports_the_state_of_the_license_service(
        self,
        db: InfrahubDatabase,
        client: TestClient,
        client_headers: dict[str, str],
        register_core_models_schema_scope_class: None,
        use_license_service: Callable[[LicenseService], None],
        case: LicenseObjectCase,
    ) -> None:
        service = RecordingLicenseService(status=case.status)
        use_license_service(service)

        with client:
            # The application startup may also read the state, depending on what ran before in the session.
            service.requested_at.clear()
            response = client.get("/api/info", headers=client_headers)

        assert response.status_code == 200
        assert response.json()["license"] == case.expected
        assert service.requested_at == [None]

    async def test_anonymous_caller_receives_the_license_object_when_anonymous_access_is_on(
        self,
        db: InfrahubDatabase,
        client: TestClient,
        register_core_models_schema_scope_class: None,
        use_license_service: Callable[[LicenseService], None],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr(config.SETTINGS.main, "allow_anonymous_access", True)
        use_license_service(RecordingLicenseService(status=EVALUATION_ENDED_STATUS))

        with client:
            response = client.get("/api/info")

        assert response.status_code == 200
        assert response.json()["license"] == EVALUATION_ENDED_OBJECT

    async def test_anonymous_caller_is_refused_when_anonymous_access_is_off(
        self,
        db: InfrahubDatabase,
        client: TestClient,
        register_core_models_schema_scope_class: None,
        use_license_service: Callable[[LicenseService], None],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr(config.SETTINGS.main, "allow_anonymous_access", False)
        service = RecordingLicenseService(status=EVALUATION_ENDED_STATUS)
        use_license_service(service)

        with client:
            # The application startup may also read the state, depending on what ran before in the session.
            service.requested_at.clear()
            response = client.get("/api/info")

        assert response.status_code == 401
        assert service.requested_at == []

    async def test_failing_license_service_reports_the_state_as_unknown(
        self,
        db: InfrahubDatabase,
        client: TestClient,
        client_headers: dict[str, str],
        register_core_models_schema_scope_class: None,
        use_license_service: Callable[[LicenseService], None],
    ) -> None:
        use_license_service(FailingLicenseService())

        with client:
            response = client.get("/api/info", headers=client_headers)

        assert response.status_code == 200
        assert response.json()["license"] == UNKNOWN_OBJECT


@pytest.fixture
def override_search_index_path() -> Generator[None]:
    old_search_index_path = config.SETTINGS.main.docs_index_path
    old_search_docs_loader = internal.search_docs_loader
    config.SETTINGS.main.docs_index_path = get_fixtures_dir() / "docs" / "search-index.json"
    internal.search_docs_loader = internal.SearchDocs()
    yield
    config.SETTINGS.main.docs_index_path = old_search_index_path
    internal.search_docs_loader = old_search_docs_loader


@pytest.fixture
def no_search_index_path() -> Generator[None]:
    old_search_index_path = config.SETTINGS.main.docs_index_path
    old_search_docs_loader = internal.search_docs_loader
    config.SETTINGS.main.docs_index_path = get_fixtures_dir() / "docs" / "no-index.json"
    internal.search_docs_loader = internal.SearchDocs()
    yield
    config.SETTINGS.main.docs_index_path = old_search_index_path
    internal.search_docs_loader = old_search_docs_loader


async def test_search_docs(client: TestClient, override_search_index_path: None) -> None:
    with client:
        response = client.get("/api/search/docs?query=guid")

    assert response.status_code == 200
    assert response.json() is not None
    response_json = response.json()
    assert isinstance(response_json, list)
    assert response_json[0]["title"] == "Guides"


async def test_search_docs_limit(client: TestClient, override_search_index_path: None) -> None:
    with client:
        response = client.get("/api/search/docs?query=a&limit=1")

    assert response.status_code == 200
    assert response.json() is not None
    response_json = response.json()
    assert isinstance(response_json, list)
    assert len(response_json) == 1


async def test_no_search_docs(client: TestClient, no_search_index_path: None) -> None:
    with client:
        response = client.get("/api/search/docs?query=guid")

    assert response.status_code == 404
    assert response.json() is not None
    response_json = response.json()
    assert response_json == {
        "data": None,
        "errors": [{"message": "documentation index not found", "extensions": {"code": 404}}],
    }


async def test_response_delay_endpoint_broadcasts(
    db: InfrahubDatabase,
    client: TestClient,
    admin_headers: dict[str, str],
    default_branch: Branch,
    register_core_models_schema: None,
    create_test_admin: Node,
    recorder_bus: BusRecorder,
) -> None:
    with client:
        response = client.post("/api/response-delay", headers=admin_headers, json={"response_delay": 1})

    assert response.status_code == 200
    assert response.json() == {"response_delay": 1}

    published = recorder_bus.messages_per_routing_key.get("refresh.settings.response_delay")
    assert published
    assert isinstance(published[0], RefreshSettingsResponseDelay)
    assert published[0].response_delay == 1


async def test_response_delay_endpoint_requires_super_admin(
    db: InfrahubDatabase,
    client: TestClient,
    client_headers: dict[str, str],
    default_branch: Branch,
    register_core_models_schema: None,
) -> None:
    with client:
        response = client.post("/api/response-delay", headers=client_headers, json={"response_delay": 1})

    assert response.status_code in {401, 403}


async def test_response_delay_message_updates_settings() -> None:
    original = config.SETTINGS.miscellaneous.response_delay
    try:
        await refresh_settings.response_delay(message=RefreshSettingsResponseDelay(response_delay=2))
        assert config.SETTINGS.miscellaneous.response_delay == 2
    finally:
        config.SETTINGS.miscellaneous.response_delay = original
