from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

import pytest

from infrahub.license.models import AcceptedValue, Banner, BannerAudience, LicenseState, LicenseStatus
from infrahub.license.status import banner_for, evaluation_status

STARTED_AT = datetime(2026, 6, 1, 9, 30, tzinfo=UTC)
ENDS_AT = datetime(2026, 7, 1, 9, 30, tzinfo=UTC)


@dataclass
class EvaluationBoundaryCase:
    name: str
    now: datetime
    expected: LicenseStatus


EVALUATION_BOUNDARY_CASES = [
    EvaluationBoundaryCase(
        name="at_the_start_is_running",
        now=STARTED_AT,
        expected=LicenseStatus(
            state=LicenseState.EVALUATION,
            accepted=AcceptedValue.EVAL,
            starts_at=STARTED_AT,
            ends_at=ENDS_AT,
        ),
    ),
    EvaluationBoundaryCase(
        name="one_second_before_day_30_is_running",
        now=datetime(2026, 7, 1, 9, 29, 59, tzinfo=UTC),
        expected=LicenseStatus(
            state=LicenseState.EVALUATION,
            accepted=AcceptedValue.EVAL,
            starts_at=STARTED_AT,
            ends_at=ENDS_AT,
        ),
    ),
    EvaluationBoundaryCase(
        name="at_day_30_has_ended",
        now=ENDS_AT,
        expected=LicenseStatus(
            state=LicenseState.EVALUATION_ENDED,
            accepted=AcceptedValue.EVAL,
            starts_at=STARTED_AT,
            ends_at=ENDS_AT,
        ),
    ),
    EvaluationBoundaryCase(
        name="after_day_30_has_ended",
        now=datetime(2026, 7, 4, 7, 0, tzinfo=UTC),
        expected=LicenseStatus(
            state=LicenseState.EVALUATION_ENDED,
            accepted=AcceptedValue.EVAL,
            starts_at=STARTED_AT,
            ends_at=ENDS_AT,
        ),
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in EVALUATION_BOUNDARY_CASES])
def test_evaluation_status_at_each_boundary(case: EvaluationBoundaryCase) -> None:
    assert evaluation_status(started_at=STARTED_AT, now=case.now) == case.expected


def test_evaluation_not_yet_recorded_reports_the_full_period_from_now() -> None:
    """An accepted evaluation with no recorded start reports 30 days from now, as if it started now."""
    now = datetime(2026, 12, 3, 14, 0, tzinfo=UTC)

    assert evaluation_status(started_at=now, now=now) == LicenseStatus(
        state=LicenseState.EVALUATION,
        accepted=AcceptedValue.EVAL,
        starts_at=now,
        ends_at=datetime(2027, 1, 2, 14, 0, tzinfo=UTC),
    )


@dataclass
class BannerCase:
    name: str
    status: LicenseStatus
    expected: Banner


NO_BANNER = Banner(audience=BannerAudience.NONE)

BANNER_CASES = [
    BannerCase(name="not_required", status=LicenseStatus(state=LicenseState.NOT_REQUIRED), expected=NO_BANNER),
    BannerCase(name="unknown", status=LicenseStatus(state=LicenseState.UNKNOWN), expected=NO_BANNER),
    BannerCase(
        name="licensed",
        status=LicenseStatus(state=LicenseState.LICENSED, accepted=AcceptedValue.YES),
        expected=NO_BANNER,
    ),
    BannerCase(
        name="evaluation",
        status=evaluation_status(started_at=STARTED_AT, now=STARTED_AT),
        expected=NO_BANNER,
    ),
    BannerCase(
        name="evaluation_ended",
        status=evaluation_status(started_at=STARTED_AT, now=ENDS_AT),
        expected=Banner(audience=BannerAudience.ALL_USERS),
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in BANNER_CASES])
def test_banner_for_each_state(case: BannerCase) -> None:
    assert banner_for(status=case.status) == case.expected


def test_every_state_has_a_banner_case() -> None:
    assert {case.status.state for case in BANNER_CASES} == set(LicenseState)
