from __future__ import annotations

import re

import pytest

from infrahub.license.models import LicenseStatus, LicenseValidity
from infrahub.license.service import LicenseServiceCommunity
from infrahub.license.startup import LicenseAgreementNotAcceptedError, ensure_license_allows_start
from tests.adapters.license import FailingLicenseService, RecordingLicenseService
from tests.helpers.log import find_logged_events, infrahub_log_payloads

NOT_ACCEPTED_MESSAGE = (
    "The Infrahub license agreement is not accepted. Set INFRAHUB_LICENSE_AGREEMENT to an accepted value "
    "on every API server and task worker; they do not start without it."
)
START_CHECK_FAILURE_EVENT = "The license service failed to answer whether this process may start; letting it start"
ACCEPTED = LicenseStatus(status=LicenseValidity.VALID)


def test_start_is_refused_with_an_error_naming_the_agreement_setting() -> None:
    service = RecordingLicenseService(status=ACCEPTED, allows_start=False)

    with pytest.raises(LicenseAgreementNotAcceptedError, match=rf"^{re.escape(NOT_ACCEPTED_MESSAGE)}$"):
        ensure_license_allows_start(service=service)


def test_start_is_allowed_when_the_service_allows_it(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level("INFO", logger="infrahub"):
        ensure_license_allows_start(service=LicenseServiceCommunity())

    assert infrahub_log_payloads(caplog) == []


def test_start_is_allowed_and_logged_when_the_start_check_raises(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level("ERROR", logger="infrahub"):
        ensure_license_allows_start(service=FailingLicenseService())

    failures = find_logged_events(caplog, event=START_CHECK_FAILURE_EVENT)
    assert [(failure["level"], failure["exc_info"]) for failure in failures] == [("error", True)]
