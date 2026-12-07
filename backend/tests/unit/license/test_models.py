from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from typing import Any

import pytest

from infrahub.license.models import Banner, BannerAudience, BannerLink, LicenseStatus, LicenseValidity

STARTS_AT = datetime(2026, 6, 1, tzinfo=UTC)
ENDS_AT = datetime(2026, 7, 1, tzinfo=UTC)


def test_status_defaults_to_no_details_and_no_banner() -> None:
    status = LicenseStatus(status=LicenseValidity.NOT_REQUIRED)

    assert (status.kind, status.label, status.starts_at, status.ends_at) == (None, None, None, None)
    assert status.banner == Banner(audience=BannerAudience.NONE, message=None, link=None)


@pytest.mark.parametrize("field_name", ["starts_at", "ends_at"])
def test_status_rejects_a_naive_date(field_name: str) -> None:
    details: dict[str, Any] = {"starts_at": STARTS_AT, "ends_at": ENDS_AT, field_name: datetime(2026, 6, 1)}  # noqa: DTZ001

    with pytest.raises(
        ValueError,
        match=rf"^License status '{field_name}' must be a timezone-aware datetime, got datetime\.datetime\(2026, 6, 1, 0, 0\)$",
    ):
        LicenseStatus(status=LicenseValidity.VALID, **details)


@pytest.mark.parametrize(
    "ends_at",
    [datetime(2026, 6, 1, tzinfo=UTC), datetime(2026, 5, 31, tzinfo=UTC)],
    ids=["at_the_start", "before_the_start"],
)
def test_status_rejects_an_end_that_is_not_after_the_start(ends_at: datetime) -> None:
    with pytest.raises(
        ValueError,
        match=rf"^License status 'ends_at' must be after 'starts_at', got 2026-06-01T00:00:00\+00:00 and {re.escape(ends_at.isoformat())}$",
    ):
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


@pytest.mark.parametrize(
    ("model", "plain"),
    [
        pytest.param(LicenseStatus, {"status": "expired"}, id="unknown_status"),
        pytest.param(Banner, {"audience": "admins", "message": "Ended"}, id="unknown_banner_audience"),
    ],
)
def test_status_rejects_an_unknown_value(model: type[LicenseStatus | Banner], plain: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match="is not a valid"):
        model(**plain)


@pytest.mark.parametrize("message", [None, "", "  "], ids=["none", "empty", "blank"])
def test_banner_shown_to_an_audience_requires_a_message(message: str | None) -> None:
    with pytest.raises(ValueError, match=r"^License banner for audience 'all_users' must have a message$"):
        Banner(audience=BannerAudience.ALL_USERS, message=message)


@pytest.mark.parametrize(
    ("label", "href"), [("", "https://example.com"), ("Contact", " ")], ids=["no_label", "blank_address"]
)
def test_banner_link_requires_a_label_and_an_address(label: str, href: str) -> None:
    with pytest.raises(ValueError, match=r"^License banner link must have a label and an address, got BannerLink\("):
        BannerLink(label=label, href=href)


def test_banner_message_with_the_end_placeholder_requires_an_end() -> None:
    banner = Banner(audience=BannerAudience.ALL_USERS, message="The evaluation ended on {ends_at}.")

    with pytest.raises(ValueError, match=r"^License banner message uses \{ends_at\} but the status has no 'ends_at'$"):
        LicenseStatus(status=LicenseValidity.INVALID, banner=banner)

    assert LicenseStatus(status=LicenseValidity.INVALID, ends_at=ENDS_AT, banner=banner).banner == banner


@dataclass
class WrongTypeCase:
    name: str
    model: type[LicenseStatus | Banner | BannerLink]
    plain: dict[str, Any]
    expected_message: str


WRONG_TYPE_CASES = [
    WrongTypeCase(
        name="kind_not_text",
        model=LicenseStatus,
        plain={"status": "valid", "kind": 5},
        expected_message="License status 'kind' must be text or None, got 5",
    ),
    WrongTypeCase(
        name="label_not_text",
        model=LicenseStatus,
        plain={"status": "valid", "label": ["Evaluation"]},
        expected_message="License status 'label' must be text or None, got ['Evaluation']",
    ),
    WrongTypeCase(
        name="banner_not_a_banner",
        model=LicenseStatus,
        plain={"status": "valid", "banner": {"audience": "none"}},
        expected_message="License status 'banner' must be a Banner, got {'audience': 'none'}",
    ),
    WrongTypeCase(
        name="message_not_text",
        model=Banner,
        plain={"audience": "all_users", "message": 1},
        expected_message="License banner 'message' must be text or None, got 1",
    ),
    WrongTypeCase(
        name="link_not_a_link",
        model=Banner,
        plain={
            "audience": "all_users",
            "message": "Ended",
            "link": {"label": "Contact", "href": "https://example.com"},
        },
        expected_message=(
            "License banner 'link' must be a BannerLink or None, got {'label': 'Contact', 'href': 'https://example.com'}"
        ),
    ),
    WrongTypeCase(
        name="link_address_not_text",
        model=BannerLink,
        plain={"label": "Contact", "href": None},
        expected_message="License banner link must have a text label and address, got BannerLink(label='Contact', href=None)",
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in WRONG_TYPE_CASES])
def test_a_field_of_the_wrong_type_is_rejected(case: WrongTypeCase) -> None:
    with pytest.raises(ValueError, match=rf"^{re.escape(case.expected_message)}$"):
        case.model(**case.plain)
