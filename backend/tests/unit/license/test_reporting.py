from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

import pytest

from infrahub.license.models import AcceptedValue, LicenseState, LicenseStatus
from infrahub.license.reporting import license_block, license_report_lines
from infrahub.telemetry.models import TelemetryLicenseData

STARTED_AT = datetime(2026, 6, 1, 9, 30, tzinfo=UTC)
ENDS_AT = datetime(2026, 7, 1, 9, 30, tzinfo=UTC)
# An evaluation that ends exactly at midnight covers the day before as its last day.
ENDS_AT_MIDNIGHT = datetime(2026, 7, 1, tzinfo=UTC)
STARTED_BEFORE_MIDNIGHT_END = datetime(2026, 6, 1, tzinfo=UTC)


def _evaluation(days_remaining: int, ends_at: datetime = ENDS_AT, started_at: datetime = STARTED_AT) -> LicenseStatus:
    return LicenseStatus(
        state=LicenseState.EVALUATION,
        accepted=AcceptedValue.EVAL,
        evaluation_starts_at=started_at,
        evaluation_ends_at=ends_at,
        days_remaining=days_remaining,
    )


def _evaluation_ended(days_since_end: int) -> LicenseStatus:
    return LicenseStatus(
        state=LicenseState.EVALUATION_ENDED,
        accepted=AcceptedValue.EVAL,
        evaluation_starts_at=STARTED_AT,
        evaluation_ends_at=ENDS_AT,
        days_since_end=days_since_end,
    )


ACCEPTED_EVAL = "License agreement: accepted (eval) in the settings of this command"


@dataclass
class ReportLinesCase:
    name: str
    status: LicenseStatus
    expected: list[str]


REPORT_LINES_CASES = [
    ReportLinesCase(name="not_required", status=LicenseStatus(state=LicenseState.NOT_REQUIRED), expected=[]),
    ReportLinesCase(
        name="agreement_accepted",
        status=LicenseStatus(state=LicenseState.AGREEMENT_ACCEPTED, accepted=AcceptedValue.YES),
        expected=["License agreement: accepted (yes) in the settings of this command"],
    ),
    ReportLinesCase(
        name="evaluation_with_several_days_left",
        status=_evaluation(days_remaining=12),
        expected=[ACCEPTED_EVAL, "  Evaluation ends on 2026-07-01, 12 days left."],
    ),
    ReportLinesCase(
        name="evaluation_with_one_day_left",
        status=_evaluation(days_remaining=1),
        expected=[ACCEPTED_EVAL, "  Evaluation ends on 2026-07-01, 1 day left."],
    ),
    ReportLinesCase(
        name="evaluation_ending_at_midnight_names_the_day_before",
        status=_evaluation(days_remaining=3, ends_at=ENDS_AT_MIDNIGHT, started_at=STARTED_BEFORE_MIDNIGHT_END),
        expected=[ACCEPTED_EVAL, "  Evaluation ends on 2026-06-30, 3 days left."],
    ),
    ReportLinesCase(
        name="evaluation_ended_less_than_a_day_ago",
        status=_evaluation_ended(days_since_end=0),
        expected=[ACCEPTED_EVAL, "  Evaluation ended on 2026-07-01, less than a day ago. Every user views a banner."],
    ),
    ReportLinesCase(
        name="evaluation_ended_one_day_ago",
        status=_evaluation_ended(days_since_end=1),
        expected=[ACCEPTED_EVAL, "  Evaluation ended on 2026-07-01, 1 day ago. Every user views a banner."],
    ),
    ReportLinesCase(
        name="evaluation_ended_several_days_ago",
        status=_evaluation_ended(days_since_end=9),
        expected=[ACCEPTED_EVAL, "  Evaluation ended on 2026-07-01, 9 days ago. Every user views a banner."],
    ),
    ReportLinesCase(
        name="unknown",
        status=LicenseStatus(state=LicenseState.UNKNOWN),
        expected=["License: the state could not be determined. Check the logs."],
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in REPORT_LINES_CASES])
def test_report_lines_per_state_when_the_start_is_allowed(test_case: ReportLinesCase) -> None:
    assert license_report_lines(may_start=True, status=test_case.status) == test_case.expected


def test_report_lines_when_the_start_is_refused_name_the_agreement_setting() -> None:
    assert license_report_lines(may_start=False, status=None) == [
        "License agreement: not accepted in the settings of this command",
        "  The API servers and task workers do not start until INFRAHUB_LICENSE_AGREEMENT is set to an accepted value.",
    ]


def test_report_lines_require_a_state_when_the_start_is_allowed() -> None:
    with pytest.raises(ValueError, match="license state is required"):
        license_report_lines(may_start=True, status=None)


@dataclass
class LicenseBlockCase:
    name: str
    status: LicenseStatus
    expected: TelemetryLicenseData | None


LICENSE_BLOCK_CASES = [
    LicenseBlockCase(name="not_required", status=LicenseStatus(state=LicenseState.NOT_REQUIRED), expected=None),
    LicenseBlockCase(
        name="agreement_accepted",
        status=LicenseStatus(state=LicenseState.AGREEMENT_ACCEPTED, accepted=AcceptedValue.YES),
        expected=TelemetryLicenseData(
            state="agreement_accepted", accepted="yes", evaluation_starts_at=None, evaluation_ends_at=None
        ),
    ),
    LicenseBlockCase(
        name="evaluation",
        status=_evaluation(days_remaining=12),
        expected=TelemetryLicenseData(
            state="evaluation",
            accepted="eval",
            evaluation_starts_at="2026-06-01T09:30:00+00:00",
            evaluation_ends_at="2026-07-01T09:30:00+00:00",
        ),
    ),
    LicenseBlockCase(
        name="evaluation_ended",
        status=_evaluation_ended(days_since_end=9),
        expected=TelemetryLicenseData(
            state="evaluation_ended",
            accepted="eval",
            evaluation_starts_at="2026-06-01T09:30:00+00:00",
            evaluation_ends_at="2026-07-01T09:30:00+00:00",
        ),
    ),
    LicenseBlockCase(
        name="unknown",
        status=LicenseStatus(state=LicenseState.UNKNOWN),
        expected=TelemetryLicenseData(
            state="unknown", accepted=None, evaluation_starts_at=None, evaluation_ends_at=None
        ),
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in LICENSE_BLOCK_CASES])
def test_license_block_per_state(test_case: LicenseBlockCase) -> None:
    assert license_block(status=test_case.status) == test_case.expected
