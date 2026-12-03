from __future__ import annotations

import re
from typing import TYPE_CHECKING

import pytest

from infrahub.license.models import AcceptedValue, LicenseState, LicenseStatus
from infrahub.license.startup import LicenseAgreementNotAcceptedError
from tests.adapters.license import RecordingLicenseService
from tests.helpers.log import infrahub_log_payloads

if TYPE_CHECKING:
    from collections.abc import Callable

    from fastapi.testclient import TestClient

    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase
    from infrahub.license.service import LicenseService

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
    service = RecordingLicenseService(
        status=LicenseStatus(state=LicenseState.AGREEMENT_ACCEPTED, accepted=AcceptedValue.YES), allows_start=False
    )
    use_license_service(service)

    with pytest.raises(LicenseAgreementNotAcceptedError, match=rf"^{re.escape(NOT_ACCEPTED_MESSAGE)}$"), client:
        pass

    assert service.startup_runs == []
    assert service.requested_at == []


async def test_api_server_logs_one_license_line_at_startup(
    db: InfrahubDatabase,
    client: TestClient,
    default_branch: Branch,
    register_core_models_schema: None,
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level("INFO", logger="infrahub"), client:
        pass

    license_lines = [payload for payload in infrahub_log_payloads(caplog) if "license_state" in payload]
    assert license_lines == [
        {
            "event": "No license is required for this deployment",
            "level": "info",
            "logger": "infrahub",
            "license_state": "not_required",
        }
    ]
