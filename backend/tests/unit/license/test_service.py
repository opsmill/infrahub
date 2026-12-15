from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import pytest

from infrahub import config
from infrahub.license.models import Banner, BannerAudience, LicenseStatus, LicenseValidity
from infrahub.license.service import (
    LicenseService,
    LicenseServiceCommunity,
    LicenseStatusReader,
    license_allows_start,
    run_license_startup,
)
from tests.adapters.license import FailingLicenseService, RecordingLicenseService
from tests.helpers.log import find_logged_events

if TYPE_CHECKING:
    from infrahub.database import InfrahubDatabase

NOW = datetime(2026, 6, 1, tzinfo=UTC)
START_CHECK_FAILURE_EVENT = "The license service failed to answer whether this process may start; letting it start"
NOT_A_BOOLEAN_EVENT = (
    "The license service answered whether this process may start with something other than a boolean; letting it start"
)
STARTUP_FAILURE_EVENT = "The license service failed its startup step; continuing the startup"
STATUS_FAILURE_EVENT = "The license service failed; reporting the license state as unknown"
WRONG_ANSWER_EVENT = (
    "The license service returned something other than a license status; reporting the license state as unknown"
)
UNKNOWN = LicenseStatus(status=LicenseValidity.UNKNOWN)
ACCEPTED = LicenseStatus(status=LicenseValidity.VALID)


class ScriptedLicenseService(LicenseService):
    """Answers each status read with the next item of a script, and raises an item that is an exception."""

    def __init__(self, script: list[Any], start_answer: Any = True) -> None:
        self._script = iter(script)
        self._start_answer = start_answer

    def may_start(self) -> bool:
        return self._start_answer

    async def on_startup(self, db: InfrahubDatabase) -> None:
        pass

    async def status(self, db: InfrahubDatabase, now: datetime | None = None) -> LicenseStatus:
        answer = next(self._script)
        if isinstance(answer, Exception):
            raise answer
        return answer


async def test_community_service_allows_start_and_requires_no_license_whatever_the_agreement(
    unconnected_db: InfrahubDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(config.SETTINGS.license, "agreement", "license-value")
    service = LicenseServiceCommunity()

    assert license_allows_start(service=service) is True
    assert await LicenseStatusReader(service=service).read(db=unconnected_db, now=NOW) == LicenseStatus(
        status=LicenseValidity.NOT_REQUIRED
    )


def test_license_allows_start_counts_an_error_as_allowed_and_logs_it(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level("ERROR", logger="infrahub"):
        allowed = license_allows_start(service=FailingLicenseService())

    assert allowed is True
    failures = find_logged_events(caplog, event=START_CHECK_FAILURE_EVENT)
    assert [(failure["level"], failure["exc_info"]) for failure in failures] == [("error", True)]


@pytest.mark.parametrize("start_answer", [None, 0, ""], ids=["none", "zero", "empty_text"])
def test_license_allows_start_counts_an_answer_that_is_not_a_boolean_as_allowed(
    start_answer: Any, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level("ERROR", logger="infrahub"):
        allowed = license_allows_start(service=ScriptedLicenseService(script=[], start_answer=start_answer))

    assert allowed is True
    failures = find_logged_events(caplog, event=NOT_A_BOOLEAN_EVENT)
    assert [(failure["level"], failure["returned_type"]) for failure in failures] == [
        ("error", type(start_answer).__name__)
    ]


async def test_run_license_startup_logs_an_error_instead_of_raising_it(
    unconnected_db: InfrahubDatabase, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level("ERROR", logger="infrahub"):
        await run_license_startup(service=FailingLicenseService(), db=unconnected_db)

    failures = find_logged_events(caplog, event=STARTUP_FAILURE_EVENT)
    assert [(failure["level"], failure["exc_info"]) for failure in failures] == [("error", True)]


async def test_reader_asks_the_service_for_the_given_time(unconnected_db: InfrahubDatabase) -> None:
    service = RecordingLicenseService(status=ACCEPTED)

    assert await LicenseStatusReader(service=service).read(db=unconnected_db, now=NOW) == ACCEPTED
    assert service.requested_at == [NOW]


async def test_reader_reports_a_failing_service_as_unknown_and_logs_each_error_type_once(
    unconnected_db: InfrahubDatabase, caplog: pytest.LogCaptureFixture
) -> None:
    """A service failing on every read leaves one traceback per error type, not one per read."""
    errors = [RuntimeError("first"), ValueError("second"), RuntimeError("third"), ValueError("fourth")]
    reader = LicenseStatusReader(service=ScriptedLicenseService(script=errors))

    with caplog.at_level("ERROR", logger="infrahub"):
        statuses = [await reader.read(db=unconnected_db) for _ in errors]

    assert statuses == [UNKNOWN, UNKNOWN, UNKNOWN, UNKNOWN]
    failures = find_logged_events(caplog, event=STATUS_FAILURE_EVENT)
    assert [(failure["level"], failure["exc_info"]) for failure in failures] == [("error", True), ("error", True)]


async def test_reader_logs_each_type_of_wrong_answer_once(
    unconnected_db: InfrahubDatabase, caplog: pytest.LogCaptureFixture
) -> None:
    """A service answering wrongly on every read leaves one error per answer type, not one per read."""
    answers = ["evaluation", None, "evaluation", None]
    reader = LicenseStatusReader(service=ScriptedLicenseService(script=answers))

    with caplog.at_level("ERROR", logger="infrahub"):
        statuses = [await reader.read(db=unconnected_db) for _ in answers]

    assert statuses == [UNKNOWN, UNKNOWN, UNKNOWN, UNKNOWN]
    assert [
        (payload["level"], payload["returned_type"]) for payload in find_logged_events(caplog, event=WRONG_ANSWER_EVENT)
    ] == [("error", "str"), ("error", "NoneType")]


KIND_NOT_TEXT: dict[str, Any] = {"kind": 5}


@pytest.mark.parametrize(
    "answer",
    [
        LicenseStatus.model_construct(status=LicenseValidity.VALID, **KIND_NOT_TEXT),
        LicenseStatus.model_construct(
            status=LicenseValidity.INVALID, banner=Banner.model_construct(audience=BannerAudience.ALL_USERS)
        ),
    ],
    ids=["kind_not_text", "banner_without_a_message"],
)
async def test_reader_reports_a_status_built_without_validation_as_unknown(
    answer: LicenseStatus, unconnected_db: InfrahubDatabase, caplog: pytest.LogCaptureFixture
) -> None:
    reader = LicenseStatusReader(service=ScriptedLicenseService(script=[answer]))

    with caplog.at_level("ERROR", logger="infrahub"):
        status = await reader.read(db=unconnected_db)

    assert status == UNKNOWN
    assert [failure["level"] for failure in find_logged_events(caplog, event=STATUS_FAILURE_EVENT)] == ["error"]
