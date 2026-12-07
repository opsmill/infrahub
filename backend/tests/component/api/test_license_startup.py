from __future__ import annotations

import re
from typing import TYPE_CHECKING

import pytest

from infrahub.license.models import LicenseStatus, LicenseValidity
from infrahub.license.startup import LicenseAgreementNotAcceptedError
from tests.adapters.license import RecordingLicenseService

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
