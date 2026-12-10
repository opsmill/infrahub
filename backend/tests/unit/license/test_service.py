from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.license.models import Banner, BannerAudience, LicenseStatus, LicenseValidity
from infrahub.license.service import (
    LicenseService,
    LicenseServiceCommunity,
    LicenseServiceUnavailable,
    license_allows_start,
    read_license_status,
    run_license_startup,
)
from tests.adapters.license import FailingLicenseService, RecordingLicenseService
from tests.helpers.log import find_logged_events

if TYPE_CHECKING:
    from infrahub.database import InfrahubDatabase

NOW = datetime(2026, 6, 1, tzinfo=UTC)
START_CHECK_FAILURE_EVENT = "The license service failed to answer whether this process may start; letting it start"
STARTUP_FAILURE_EVENT = "The license service failed its startup step; continuing the startup"
STATUS_FAILURE_EVENT = "The license service failed; reporting the license state as unknown"
WRONG_ANSWER_EVENT = (
    "The license service returned something other than a license status; reporting the license state as unknown"
)
UNKNOWN = LicenseStatus(status=LicenseValidity.UNKNOWN)
ACCEPTED = LicenseStatus(status=LicenseValidity.VALID)


async def test_community_service_allows_start_and_requires_no_license(unconnected_db: InfrahubDatabase) -> None:
    service = LicenseServiceCommunity()

    assert license_allows_start(service=service) is True
    await run_license_startup(service=service, db=unconnected_db)
    assert await read_license_status(service=service, db=unconnected_db, now=NOW) == LicenseStatus(
        status=LicenseValidity.NOT_REQUIRED
    )


async def test_unavailable_service_allows_start_and_reports_unknown(unconnected_db: InfrahubDatabase) -> None:
    service = LicenseServiceUnavailable()

    assert license_allows_start(service=service) is True
    await run_license_startup(service=service, db=unconnected_db)
    assert await read_license_status(service=service, db=unconnected_db) == UNKNOWN


@pytest.mark.parametrize("allows_start", [True, False], ids=["allowed", "refused"])
def test_license_allows_start_returns_the_answer_of_the_service(allows_start: bool) -> None:
    service = RecordingLicenseService(status=ACCEPTED, allows_start=allows_start)

    assert license_allows_start(service=service) is allows_start


def test_license_allows_start_counts_an_error_as_allowed_and_logs_it(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level("ERROR", logger="infrahub"):
        allowed = license_allows_start(service=FailingLicenseService())

    assert allowed is True
    failures = find_logged_events(caplog, event=START_CHECK_FAILURE_EVENT)
    assert [(failure["level"], failure["exc_info"]) for failure in failures] == [("error", True)]


async def test_run_license_startup_runs_the_startup_step_with_the_database(unconnected_db: InfrahubDatabase) -> None:
    service = RecordingLicenseService(status=ACCEPTED)

    await run_license_startup(service=service, db=unconnected_db)

    assert service.startup_runs == [unconnected_db]


async def test_run_license_startup_logs_an_error_instead_of_raising_it(
    unconnected_db: InfrahubDatabase, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level("ERROR", logger="infrahub"):
        await run_license_startup(service=FailingLicenseService(), db=unconnected_db)

    failures = find_logged_events(caplog, event=STARTUP_FAILURE_EVENT)
    assert [(failure["level"], failure["exc_info"]) for failure in failures] == [("error", True)]


async def test_read_license_status_returns_the_service_status_for_the_given_time(
    unconnected_db: InfrahubDatabase,
) -> None:
    service = RecordingLicenseService(status=ACCEPTED)

    assert await read_license_status(service=service, db=unconnected_db, now=NOW) == ACCEPTED
    assert service.requested_at == [NOW]


async def test_read_license_status_reports_a_failing_service_as_unknown_and_logs_the_traceback(
    unconnected_db: InfrahubDatabase, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level("ERROR", logger="infrahub"):
        status = await read_license_status(service=FailingLicenseService(), db=unconnected_db, now=NOW)

    assert status == UNKNOWN
    failures = find_logged_events(caplog, event=STATUS_FAILURE_EVENT)
    assert [(failure["level"], failure["exc_info"]) for failure in failures] == [("error", True)]


async def test_read_license_status_logs_a_repeated_failure_once(
    unconnected_db: InfrahubDatabase, caplog: pytest.LogCaptureFixture
) -> None:
    """A service failing on every request leaves one traceback, not one per request."""
    service = FailingLicenseService()

    with caplog.at_level("ERROR", logger="infrahub"):
        statuses = [await read_license_status(service=service, db=unconnected_db) for _ in range(3)]

    assert statuses == [UNKNOWN, UNKNOWN, UNKNOWN]
    assert len(find_logged_events(caplog, event=STATUS_FAILURE_EVENT)) == 1


async def test_read_license_status_logs_each_kind_of_failure_once(
    unconnected_db: InfrahubDatabase, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level("ERROR", logger="infrahub"):
        for error_type in (RuntimeError, ValueError, RuntimeError, ValueError):
            await read_license_status(service=FailingLicenseService(error_type=error_type), db=unconnected_db)

    assert len(find_logged_events(caplog, event=STATUS_FAILURE_EVENT)) == 2


class WrongAnswerLicenseService(LicenseService):
    """Answers with values of the wrong type, as a defective service could."""

    def __init__(self, answer: Any = None, start_answer: Any = True) -> None:
        self._answer = answer
        self._start_answer = start_answer

    def may_start(self) -> bool:
        return self._start_answer

    async def on_startup(self, db: InfrahubDatabase) -> None:
        pass

    async def status(self, db: InfrahubDatabase, now: datetime | None = None) -> LicenseStatus:
        return self._answer


async def test_read_license_status_reports_an_answer_that_is_not_a_status_as_unknown(
    unconnected_db: InfrahubDatabase, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level("ERROR", logger="infrahub"):
        status = await read_license_status(service=WrongAnswerLicenseService(answer="evaluation"), db=unconnected_db)

    assert status == UNKNOWN
    assert find_logged_events(
        caplog,
        event=WRONG_ANSWER_EVENT,
        returned_type="str",
    )


async def test_read_license_status_logs_each_type_of_wrong_answer_once(
    unconnected_db: InfrahubDatabase, caplog: pytest.LogCaptureFixture
) -> None:
    """A service answering wrongly on every request leaves one error per answer type, not one per request."""
    with caplog.at_level("ERROR", logger="infrahub"):
        statuses = [
            await read_license_status(service=WrongAnswerLicenseService(answer=answer), db=unconnected_db)
            for answer in ("evaluation", None, "evaluation", None)
        ]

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
async def test_read_license_status_reports_a_status_built_without_validation_as_unknown(
    answer: LicenseStatus, unconnected_db: InfrahubDatabase, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level("ERROR", logger="infrahub"):
        status = await read_license_status(service=WrongAnswerLicenseService(answer=answer), db=unconnected_db)

    assert status == UNKNOWN
    assert [failure["level"] for failure in find_logged_events(caplog, event=STATUS_FAILURE_EVENT)] == ["error"]


class UnhashableMeta(type):
    """Builds classes that cannot be hashed, as a metaclass that defines equality without a hash does."""

    def __hash__(cls) -> int:
        raise TypeError(f"unhashable type: '{type(cls).__name__}'")


class UnhashableAnswer(metaclass=UnhashableMeta):
    pass


class UnhashableError(RuntimeError, metaclass=UnhashableMeta):
    pass


@dataclass
class UnhashableTypeCase:
    name: str
    service: LicenseService
    event: str


UNHASHABLE_TYPE_CASES = [
    UnhashableTypeCase(
        name="failure", service=FailingLicenseService(error_type=UnhashableError), event=STATUS_FAILURE_EVENT
    ),
    UnhashableTypeCase(
        name="wrong_answer", service=WrongAnswerLicenseService(answer=UnhashableAnswer()), event=WRONG_ANSWER_EVENT
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in UNHASHABLE_TYPE_CASES])
async def test_read_license_status_logs_an_unhashable_type_once(
    case: UnhashableTypeCase, unconnected_db: InfrahubDatabase, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level("ERROR", logger="infrahub"):
        statuses = [await read_license_status(service=case.service, db=unconnected_db) for _ in range(2)]

    assert statuses == [UNKNOWN, UNKNOWN]
    assert len(find_logged_events(caplog, event=case.event)) == 1


@pytest.mark.parametrize("start_answer", [None, 0, ""], ids=["none", "zero", "empty_text"])
def test_license_allows_start_counts_an_answer_that_is_not_a_boolean_as_allowed(
    start_answer: Any, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level("ERROR", logger="infrahub"):
        allowed = license_allows_start(service=WrongAnswerLicenseService(start_answer=start_answer))

    assert allowed is True
    assert find_logged_events(
        caplog,
        event=(
            "The license service answered whether this process may start with something other than a boolean; "
            "letting it start"
        ),
        returned_type=type(start_answer).__name__,
    )
