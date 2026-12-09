from __future__ import annotations

import re
from typing import TYPE_CHECKING

import pytest

from infrahub import config
from infrahub.license import service as license_service_module
from infrahub.license.models import LicenseStatus, LicenseValidity
from infrahub.license.service import LicenseServiceCommunity
from infrahub.license.startup import LicenseAgreementNotAcceptedError
from tests.adapters.license import FailingLicenseService, RecordingLicenseService
from tests.helpers.log import infrahub_log_payloads

if TYPE_CHECKING:
    from collections.abc import Callable

    from fastapi.testclient import TestClient

    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase
    from infrahub.license.service import LicenseService

LICENSE_SERVICE_ERRORS = [
    ("error", "The license service failed to answer whether this process may start; letting it start", True),
    ("error", "The license service failed its startup step; continuing the startup", True),
    ("error", "The license service failed; reporting the license state as unknown", True),
]
UNKNOWN_LICENSE = {
    "status": "unknown",
    "kind": None,
    "label": None,
    "starts_at": None,
    "ends_at": None,
    "banner": {"audience": "none", "message": None, "link": None},
}
NOT_REQUIRED_LICENSE = {**UNKNOWN_LICENSE, "status": "not_required"}

NOT_ACCEPTED_MESSAGE = (
    "The Infrahub license agreement is not accepted. Set INFRAHUB_LICENSE_AGREEMENT to an accepted value "
    "on every API server and task worker; they do not start without it."
)


async def test_api_server_refuses_to_start_when_the_license_service_refuses(
    db: InfrahubDatabase,
    client: TestClient,
    default_branch: Branch,
    register_core_models_schema: None,
    use_license_service: Callable[[LicenseService], None],
) -> None:
    service = RecordingLicenseService(status=LicenseStatus(status=LicenseValidity.VALID), allows_start=False)
    use_license_service(service)

    with pytest.raises(LicenseAgreementNotAcceptedError, match=rf"^{re.escape(NOT_ACCEPTED_MESSAGE)}$"), client:
        pass

    assert service.startup_runs == []
    assert service.requested_at == []


async def test_api_server_runs_the_license_startup_step_once_without_reading_the_state(
    db: InfrahubDatabase,
    client: TestClient,
    default_branch: Branch,
    register_core_models_schema: None,
    use_license_service: Callable[[LicenseService], None],
) -> None:
    service = RecordingLicenseService(status=LicenseStatus(status=LicenseValidity.VALID))
    use_license_service(service)

    with client:
        pass

    assert len(service.startup_runs) == 1
    assert service.requested_at == []


async def test_api_server_starts_and_reports_unknown_when_the_license_service_fails(
    db: InfrahubDatabase,
    client: TestClient,
    client_headers: dict[str, str],
    default_branch: Branch,
    register_core_models_schema: None,
    use_license_service: Callable[[LicenseService], None],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # A failure type logged by an earlier test in the process is not logged again.
    monkeypatch.setattr(license_service_module, "_reported_failure_types", set())
    use_license_service(FailingLicenseService())

    with caplog.at_level("INFO", logger="infrahub"), client:
        response = client.get("/api/info", headers=client_headers)

    assert response.status_code == 200
    assert response.json()["license"] == UNKNOWN_LICENSE
    license_errors = [
        (payload["level"], payload["event"], payload["exc_info"])
        for payload in infrahub_log_payloads(caplog)
        if "license service" in payload["event"]
    ]
    assert license_errors == LICENSE_SERVICE_ERRORS


async def test_community_api_server_starts_and_reports_not_required_with_the_agreement_set(
    db: InfrahubDatabase,
    client: TestClient,
    client_headers: dict[str, str],
    default_branch: Branch,
    register_core_models_schema: None,
    use_license_service: Callable[[LicenseService], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(config.SETTINGS.license, "agreement", "license-value")
    use_license_service(LicenseServiceCommunity())

    with client:
        response = client.get("/api/info", headers=client_headers)

    assert response.status_code == 200
    assert response.json()["license"] == NOT_REQUIRED_LICENSE
