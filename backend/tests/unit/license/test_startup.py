from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.license.models import AcceptedValue, LicenseState, LicenseStatus
from infrahub.license.reporting import log_license_state
from infrahub.license.service import LicenseServiceCommunity
from infrahub.license.startup import (
    LicenseAgreementNotAcceptedError,
    apply_license_at_startup,
    ensure_license_allows_start,
)
from tests.adapters.license import FailingLicenseService, RecordingLicenseService
from tests.helpers.log import find_logged_events, infrahub_log_payloads

if TYPE_CHECKING:
    from infrahub.database import InfrahubDatabase

NOT_ACCEPTED_MESSAGE = (
    "The Infrahub license agreement is not accepted. Set INFRAHUB_LICENSE_AGREEMENT to an accepted value "
    "on every API server and task worker; they do not start without it."
)
START_CHECK_FAILURE_EVENT = "The license service failed to answer whether this process may start; letting it start"
STARTUP_FAILURE_EVENT = "The license service failed its startup step; continuing the startup"
UNKNOWN_EVENT = "The license state could not be determined; see the error logged before"
ACCEPTED = LicenseStatus(state=LicenseState.AGREEMENT_ACCEPTED, accepted=AcceptedValue.YES)
EVALUATION_STARTS_AT = datetime(2026, 5, 1, tzinfo=UTC)
EVALUATION_ENDS_AT = datetime(2026, 5, 31, tzinfo=UTC)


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


async def test_startup_runs_the_startup_step_then_logs_the_state_once(
    unconnected_db: InfrahubDatabase, caplog: pytest.LogCaptureFixture
) -> None:
    service = RecordingLicenseService(status=ACCEPTED)

    with caplog.at_level("INFO", logger="infrahub"):
        await apply_license_at_startup(service=service, db=unconnected_db)

    assert service.startup_runs == [unconnected_db]
    assert service.requested_at == [None]
    assert infrahub_log_payloads(caplog) == [
        {
            "event": "The license agreement is accepted",
            "level": "info",
            "logger": "infrahub",
            "license_state": "agreement_accepted",
            "license_accepted": "yes",
        }
    ]


async def test_startup_logs_a_failing_startup_step_and_an_unknown_state(
    unconnected_db: InfrahubDatabase, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level("INFO", logger="infrahub"):
        await apply_license_at_startup(service=FailingLicenseService(), db=unconnected_db)

    failures = find_logged_events(caplog, event=STARTUP_FAILURE_EVENT)
    assert [(failure["level"], failure["exc_info"]) for failure in failures] == [("error", True)]
    state_lines = [payload for payload in infrahub_log_payloads(caplog) if "license_state" in payload]
    assert state_lines == [{"event": UNKNOWN_EVENT, "level": "error", "logger": "infrahub", "license_state": "unknown"}]


@dataclass
class StateLineCase:
    name: str
    status: LicenseStatus
    expected: dict[str, Any]


STATE_LINE_CASES = [
    StateLineCase(
        name="not_required",
        status=LicenseStatus(state=LicenseState.NOT_REQUIRED),
        expected={
            "event": "No license is required for this deployment",
            "level": "info",
            "logger": "infrahub",
            "license_state": "not_required",
        },
    ),
    StateLineCase(
        name="agreement_accepted",
        status=ACCEPTED,
        expected={
            "event": "The license agreement is accepted",
            "level": "info",
            "logger": "infrahub",
            "license_state": "agreement_accepted",
            "license_accepted": "yes",
        },
    ),
    StateLineCase(
        name="evaluation",
        status=LicenseStatus(
            state=LicenseState.EVALUATION,
            accepted=AcceptedValue.EVAL,
            evaluation_starts_at=EVALUATION_STARTS_AT,
            evaluation_ends_at=EVALUATION_ENDS_AT,
            days_remaining=12,
        ),
        expected={
            "event": "Evaluation in progress",
            "level": "info",
            "logger": "infrahub",
            "license_state": "evaluation",
            "license_accepted": "eval",
            "license_evaluation_starts_at": "2026-05-01T00:00:00+00:00",
            "license_evaluation_ends_at": "2026-05-31T00:00:00+00:00",
            "license_days_remaining": 12,
        },
    ),
    StateLineCase(
        name="evaluation_ended",
        status=LicenseStatus(
            state=LicenseState.EVALUATION_ENDED,
            accepted=AcceptedValue.EVAL,
            evaluation_starts_at=EVALUATION_STARTS_AT,
            evaluation_ends_at=EVALUATION_ENDS_AT,
            days_since_end=3,
        ),
        expected={
            "event": "The evaluation has ended; every user views a banner",
            "level": "warning",
            "logger": "infrahub",
            "license_state": "evaluation_ended",
            "license_accepted": "eval",
            "license_evaluation_starts_at": "2026-05-01T00:00:00+00:00",
            "license_evaluation_ends_at": "2026-05-31T00:00:00+00:00",
            "license_days_since_end": 3,
        },
    ),
    StateLineCase(
        name="unknown",
        status=LicenseStatus(state=LicenseState.UNKNOWN),
        expected={"event": UNKNOWN_EVENT, "level": "error", "logger": "infrahub", "license_state": "unknown"},
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in STATE_LINE_CASES])
def test_each_state_is_logged_as_one_line_at_its_level(
    caplog: pytest.LogCaptureFixture, test_case: StateLineCase
) -> None:
    with caplog.at_level("INFO", logger="infrahub"):
        log_license_state(status=test_case.status)

    assert infrahub_log_payloads(caplog) == [test_case.expected]
