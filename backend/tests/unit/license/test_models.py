from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from typing import Any

import pytest

from infrahub.license.models import AcceptedValue, LicenseState, LicenseStatus

STARTS_AT = datetime(2026, 6, 1, tzinfo=UTC)
ENDS_AT = datetime(2026, 7, 1, tzinfo=UTC)
EVALUATION_DATES: dict[str, Any] = {"starts_at": STARTS_AT, "ends_at": ENDS_AT}


@dataclass
class ValidStatusCase:
    name: str
    state: LicenseState
    details: dict[str, Any]


VALID_STATUS_CASES = [
    ValidStatusCase(name="not_required", state=LicenseState.NOT_REQUIRED, details={}),
    ValidStatusCase(name="unknown", state=LicenseState.UNKNOWN, details={}),
    ValidStatusCase(name="licensed", state=LicenseState.LICENSED, details={"accepted": AcceptedValue.YES}),
    ValidStatusCase(
        name="evaluation",
        state=LicenseState.EVALUATION,
        details={"accepted": AcceptedValue.EVAL, "days_remaining": 12, **EVALUATION_DATES},
    ),
    ValidStatusCase(
        name="evaluation_ended",
        state=LicenseState.EVALUATION_ENDED,
        details={"accepted": AcceptedValue.EVAL, "days_since_end": 0, **EVALUATION_DATES},
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in VALID_STATUS_CASES])
def test_status_keeps_the_details_its_state_carries(case: ValidStatusCase) -> None:
    status = LicenseStatus(state=case.state, **case.details)

    assert status.state is case.state
    for name, value in case.details.items():
        assert getattr(status, name) == value


def test_every_state_has_a_valid_status_case() -> None:
    assert {case.state for case in VALID_STATUS_CASES} == set(LicenseState)


@dataclass
class InvalidStatusCase:
    name: str
    state: LicenseState
    details: dict[str, Any]
    expected_message: str


INVALID_STATUS_CASES = [
    InvalidStatusCase(
        name="not_required_with_an_accepted_value",
        state=LicenseState.NOT_REQUIRED,
        details={"accepted": AcceptedValue.YES},
        expected_message="License status 'not_required' must set exactly [], got ['accepted']",
    ),
    InvalidStatusCase(
        name="unknown_with_evaluation_dates",
        state=LicenseState.UNKNOWN,
        details=EVALUATION_DATES,
        expected_message=("License status 'unknown' must set exactly [], got ['ends_at', 'starts_at']"),
    ),
    InvalidStatusCase(
        name="licensed_without_the_accepted_value",
        state=LicenseState.LICENSED,
        details={},
        expected_message="License status 'licensed' must set exactly ['accepted'], got []",
    ),
    InvalidStatusCase(
        name="licensed_with_days_remaining",
        state=LicenseState.LICENSED,
        details={"accepted": AcceptedValue.YES, "days_remaining": 3},
        expected_message=(
            "License status 'licensed' must set exactly ['accepted'], got ['accepted', 'days_remaining']"
        ),
    ),
    InvalidStatusCase(
        name="evaluation_without_dates",
        state=LicenseState.EVALUATION,
        details={"accepted": AcceptedValue.EVAL, "days_remaining": 12},
        expected_message=(
            "License status 'evaluation' must set exactly "
            "['accepted', 'days_remaining', 'ends_at', 'starts_at'], "
            "got ['accepted', 'days_remaining']"
        ),
    ),
    InvalidStatusCase(
        name="evaluation_with_days_since_end",
        state=LicenseState.EVALUATION,
        details={"accepted": AcceptedValue.EVAL, "days_since_end": 1, **EVALUATION_DATES},
        expected_message=(
            "License status 'evaluation' must set exactly "
            "['accepted', 'days_remaining', 'ends_at', 'starts_at'], "
            "got ['accepted', 'days_since_end', 'ends_at', 'starts_at']"
        ),
    ),
    InvalidStatusCase(
        name="evaluation_ended_with_days_remaining",
        state=LicenseState.EVALUATION_ENDED,
        details={"accepted": AcceptedValue.EVAL, "days_remaining": 1, **EVALUATION_DATES},
        expected_message=(
            "License status 'evaluation_ended' must set exactly "
            "['accepted', 'days_since_end', 'ends_at', 'starts_at'], "
            "got ['accepted', 'days_remaining', 'ends_at', 'starts_at']"
        ),
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in INVALID_STATUS_CASES])
def test_status_rejects_a_detail_its_state_does_not_carry(case: InvalidStatusCase) -> None:
    with pytest.raises(ValueError, match=rf"^{re.escape(case.expected_message)}$"):
        LicenseStatus(state=case.state, **case.details)


@pytest.mark.parametrize("field_name", ["starts_at", "ends_at"])
def test_status_rejects_a_naive_evaluation_date(field_name: str) -> None:
    details: dict[str, Any] = {**EVALUATION_DATES, field_name: datetime(2026, 6, 1)}  # noqa: DTZ001

    with pytest.raises(
        ValueError,
        match=rf"^License status '{field_name}' must be a timezone-aware datetime, got datetime\.datetime\(2026, 6, 1, 0, 0\)$",
    ):
        LicenseStatus(state=LicenseState.EVALUATION, accepted=AcceptedValue.EVAL, days_remaining=12, **details)


def test_status_normalizes_evaluation_dates_to_utc() -> None:
    athens = timezone(timedelta(hours=3))

    status = LicenseStatus(
        state=LicenseState.EVALUATION,
        accepted=AcceptedValue.EVAL,
        starts_at=datetime(2026, 6, 1, 3, 0, tzinfo=athens),
        ends_at=datetime(2026, 7, 1, 3, 0, tzinfo=athens),
        days_remaining=30,
    )

    assert status.starts_at == STARTS_AT
    assert status.ends_at == ENDS_AT
    assert status.starts_at is not None
    assert status.starts_at.tzinfo is UTC
    assert status.ends_at is not None
    assert status.ends_at.tzinfo is UTC


def test_status_converts_plain_text_from_a_replacing_service() -> None:
    plain: dict[str, Any] = {"state": "licensed", "accepted": "yes"}

    status = LicenseStatus(**plain)

    assert status == LicenseStatus(state=LicenseState.LICENSED, accepted=AcceptedValue.YES)
    assert isinstance(status.state, LicenseState)
    assert isinstance(status.accepted, AcceptedValue)


@pytest.mark.parametrize(
    "plain",
    [
        pytest.param({"state": "expired"}, id="unknown_state"),
        pytest.param({"state": "licensed", "accepted": "no"}, id="unknown_accepted_value"),
    ],
)
def test_status_rejects_an_unknown_value(plain: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match="is not a valid"):
        LicenseStatus(**plain)
