from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from typing import Any

import pytest
from pydantic import ValidationError

from infrahub.license.models import Banner, BannerAudience, BannerLink, LicenseStatus, LicenseValidity

STARTS_AT = datetime(2026, 6, 1, tzinfo=UTC)
ENDS_AT = datetime(2026, 7, 1, tzinfo=UTC)


def rejected_fields(error: ValidationError) -> list[tuple[int | str, ...]]:
    return [details["loc"] for details in error.errors()]


@pytest.mark.parametrize(
    "ends_at",
    [datetime(2026, 6, 1, tzinfo=UTC), datetime(2026, 5, 31, tzinfo=UTC)],
    ids=["at_the_start", "before_the_start"],
)
def test_status_rejects_an_end_that_is_not_after_the_start(ends_at: datetime) -> None:
    message = (
        f"License status 'ends_at' must be after 'starts_at', got 2026-06-01T00:00:00+00:00 and {ends_at.isoformat()}"
    )

    with pytest.raises(ValidationError, match=re.escape(message)):
        LicenseStatus(status=LicenseValidity.VALID, starts_at=STARTS_AT, ends_at=ends_at)


def test_status_normalizes_dates_to_utc() -> None:
    athens = timezone(timedelta(hours=3))

    status = LicenseStatus(
        status=LicenseValidity.VALID,
        starts_at=datetime(2026, 6, 1, 3, 0, tzinfo=athens),
        ends_at=datetime(2026, 7, 1, 3, 0, tzinfo=athens),
    )

    assert status.starts_at == STARTS_AT
    assert status.ends_at == ENDS_AT
    assert status.starts_at is not None
    assert status.starts_at.tzinfo is UTC
    assert status.ends_at is not None
    assert status.ends_at.tzinfo is UTC


def test_status_converts_plain_text_from_a_replacing_service() -> None:
    banner_text: dict[str, Any] = {"audience": "all_users", "message": "Ended"}
    status_text: dict[str, Any] = {"status": "invalid"}

    status = LicenseStatus(**status_text, banner=Banner(**banner_text))

    assert status.status is LicenseValidity.INVALID
    assert status.banner.audience is BannerAudience.ALL_USERS


@pytest.mark.parametrize("message", [None, "", "  "], ids=["none", "empty", "blank"])
def test_banner_shown_to_an_audience_requires_a_message(message: str | None) -> None:
    with pytest.raises(ValidationError, match=re.escape("License banner for audience 'all_users' must have a message")):
        Banner(audience=BannerAudience.ALL_USERS, message=message)


@dataclass(frozen=True)
class InvalidBannerLinkCase:
    name: str
    label: str
    href: str
    blank_field: str


INVALID_BANNER_LINK_CASES: list[InvalidBannerLinkCase] = [
    InvalidBannerLinkCase(name="no_label", label="", href="https://example.com", blank_field="label"),
    InvalidBannerLinkCase(name="blank_address", label="Contact", href=" ", blank_field="href"),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in INVALID_BANNER_LINK_CASES])
def test_banner_link_requires_a_label_and_an_address(test_case: InvalidBannerLinkCase) -> None:
    with pytest.raises(ValidationError, match=r"must not be blank") as exc_info:
        BannerLink(label=test_case.label, href=test_case.href)

    assert rejected_fields(exc_info.value) == [(test_case.blank_field,)]


def test_banner_message_with_the_end_placeholder_requires_an_end() -> None:
    banner = Banner(audience=BannerAudience.ALL_USERS, message="The evaluation ended on {ends_at}.")

    with pytest.raises(
        ValidationError, match=re.escape("License banner message uses {ends_at} but the status has no 'ends_at'")
    ):
        LicenseStatus(status=LicenseValidity.INVALID, banner=banner)

    assert LicenseStatus(status=LicenseValidity.INVALID, ends_at=ENDS_AT, banner=banner).banner == banner


def test_status_rejects_a_date_given_as_text() -> None:
    date_as_text: dict[str, Any] = {"starts_at": "2026-06-01T00:00:00+00:00"}

    with pytest.raises(ValidationError, match=r"starts_at") as exc_info:
        LicenseStatus(status=LicenseValidity.VALID, **date_as_text)

    assert rejected_fields(exc_info.value) == [("starts_at",)]


def test_status_rejects_a_field_it_does_not_declare() -> None:
    misspelled_label: dict[str, Any] = {"lable": "Evaluation"}

    with pytest.raises(ValidationError, match=r"lable") as exc_info:
        LicenseStatus(status=LicenseValidity.VALID, **misspelled_label)

    assert rejected_fields(exc_info.value) == [("lable",)]
