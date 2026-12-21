from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

import pytest

from infrahub.license.models import LicenseStatus, LicenseValidity
from infrahub.license.reporting import license_block, license_report_lines
from infrahub.telemetry.models import TelemetryLicenseData

STARTS_AT = datetime(2026, 6, 1, 9, 30, tzinfo=UTC)
ENDS_AT = datetime(2026, 7, 1, 9, 30, tzinfo=UTC)
WITH_PERIOD = LicenseStatus(
    status=LicenseValidity.VALID, kind="evaluation", label="Evaluation", starts_at=STARTS_AT, ends_at=ENDS_AT
)


@dataclass
class ReportLinesCase:
    name: str
    status: LicenseStatus
    expected: list[str]


REPORT_LINES_CASES: list[ReportLinesCase] = [
    ReportLinesCase(name="not_required", status=LicenseStatus(status=LicenseValidity.NOT_REQUIRED), expected=[]),
    ReportLinesCase(
        name="status_without_a_label",
        status=LicenseStatus(status=LicenseValidity.VALID),
        expected=["License: valid"],
    ),
    ReportLinesCase(
        name="label_with_a_period",
        status=WITH_PERIOD,
        expected=[
            "License: Evaluation",
            "  Starts at 2026-06-01T09:30:00+00:00",
            "  Ends at 2026-07-01T09:30:00+00:00",
        ],
    ),
    ReportLinesCase(
        name="end_only",
        status=LicenseStatus(status=LicenseValidity.INVALID, label="Evaluation ended", ends_at=ENDS_AT),
        expected=["License: Evaluation ended", "  Ends at 2026-07-01T09:30:00+00:00"],
    ),
    ReportLinesCase(
        name="unknown",
        status=LicenseStatus(status=LicenseValidity.UNKNOWN),
        expected=["License: the status could not be determined. Check the logs."],
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in REPORT_LINES_CASES])
def test_report_lines_when_the_start_is_allowed(test_case: ReportLinesCase) -> None:
    assert license_report_lines(may_start=True, status=test_case.status) == test_case.expected


def test_report_lines_when_the_start_is_refused_name_the_agreement_setting() -> None:
    assert license_report_lines(may_start=False, status=None) == [
        "License agreement: not accepted in the settings of this command",
        "  The API servers and task workers do not start until INFRAHUB_LICENSE_AGREEMENT is set to an accepted value.",
    ]


def test_report_lines_require_a_status_when_the_start_is_allowed() -> None:
    with pytest.raises(ValueError, match=r"^The license status is required when the license service allows the start$"):
        license_report_lines(may_start=True, status=None)


@dataclass
class LicenseBlockCase:
    name: str
    status: LicenseStatus
    expected: TelemetryLicenseData | None


LICENSE_BLOCK_CASES: list[LicenseBlockCase] = [
    LicenseBlockCase(name="not_required", status=LicenseStatus(status=LicenseValidity.NOT_REQUIRED), expected=None),
    LicenseBlockCase(
        name="status_only",
        status=LicenseStatus(status=LicenseValidity.VALID, label="Licensed"),
        expected=TelemetryLicenseData(status="valid", kind=None, starts_at=None, ends_at=None),
    ),
    LicenseBlockCase(
        name="kind_and_period",
        status=WITH_PERIOD,
        expected=TelemetryLicenseData(
            status="valid",
            kind="evaluation",
            starts_at="2026-06-01T09:30:00+00:00",
            ends_at="2026-07-01T09:30:00+00:00",
        ),
    ),
    LicenseBlockCase(
        name="unknown",
        status=LicenseStatus(status=LicenseValidity.UNKNOWN),
        expected=TelemetryLicenseData(status="unknown", kind=None, starts_at=None, ends_at=None),
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in LICENSE_BLOCK_CASES])
def test_license_block_per_status(test_case: LicenseBlockCase) -> None:
    assert license_block(status=test_case.status) == test_case.expected
