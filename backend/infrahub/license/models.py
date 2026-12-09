from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum

ENDS_AT_PLACEHOLDER = "{ends_at}"


def _require_optional_text(owner: str, field_name: str, value: object) -> None:
    if value is not None and not isinstance(value, str):
        raise ValueError(f"{owner} '{field_name}' must be text or None, got {value!r}")


class LicenseValidity(StrEnum):
    """Whether the license of a deployment is valid; only a replacing license service reports `valid` or `invalid`."""

    NOT_REQUIRED = "not_required"
    VALID = "valid"
    INVALID = "invalid"
    UNKNOWN = "unknown"
    """The license service failed, so the status could not be determined."""


class BannerAudience(StrEnum):
    NONE = "none"
    ALL_USERS = "all_users"


@dataclass(frozen=True)
class BannerLink:
    label: str
    href: str

    def __post_init__(self) -> None:
        if not isinstance(self.label, str) or not isinstance(self.href, str):
            raise ValueError(f"License banner link must have a text label and address, got {self!r}")
        if not self.label.strip() or not self.href.strip():
            raise ValueError(f"License banner link must have a label and an address, got {self!r}")


@dataclass(frozen=True)
class Banner:
    audience: BannerAudience = BannerAudience.NONE

    message: str | None = None
    """Text of the banner; it may contain `{ends_at}`, which the UI shows as a date in the viewer's time zone."""

    link: BannerLink | None = None

    def __post_init__(self) -> None:
        # The dataclass is frozen, so normalizing a field has to bypass its own __setattr__.
        object.__setattr__(self, "audience", BannerAudience(self.audience))
        _require_optional_text(owner="License banner", field_name="message", value=self.message)
        if self.link is not None and not isinstance(self.link, BannerLink):
            raise ValueError(f"License banner 'link' must be a BannerLink or None, got {self.link!r}")
        if self.audience is not BannerAudience.NONE and not (self.message and self.message.strip()):
            raise ValueError(f"License banner for audience '{self.audience}' must have a message")


_DATETIME_FIELDS = ("starts_at", "ends_at")


@dataclass(frozen=True)
class LicenseStatus:
    """The license of a deployment as a license service reports it; raises ValueError on a value the API cannot show.

    The backend decides nothing from `kind` or `label` and only copies them to its outputs, so a replacing service
    can add a situation without a backend change.
    """

    status: LicenseValidity

    kind: str | None = None
    """Machine-readable name of the situation, such as an evaluation; sent with telemetry."""

    label: str | None = None
    """Name of the situation for the UI and the upgrade output."""

    starts_at: datetime | None = None
    """First instant of the current evaluation or license, in UTC."""

    ends_at: datetime | None = None
    """First instant after it, in UTC."""

    banner: Banner = field(default_factory=Banner)

    def __post_init__(self) -> None:
        # A replacing service may pass plain text; converting it here rejects an unknown value inside the service call.
        object.__setattr__(self, "status", LicenseValidity(self.status))
        _require_optional_text(owner="License status", field_name="kind", value=self.kind)
        _require_optional_text(owner="License status", field_name="label", value=self.label)
        if not isinstance(self.banner, Banner):
            raise ValueError(f"License status 'banner' must be a Banner, got {self.banner!r}")
        for field_name in _DATETIME_FIELDS:
            value = getattr(self, field_name)
            if value is None:
                continue
            if not isinstance(value, datetime) or value.utcoffset() is None:
                raise ValueError(f"License status '{field_name}' must be a timezone-aware datetime, got {value!r}")
            object.__setattr__(self, field_name, value.astimezone(UTC))
        if self.starts_at is not None and self.ends_at is not None and self.ends_at <= self.starts_at:
            raise ValueError(
                f"License status 'ends_at' must be after 'starts_at', got {self.starts_at.isoformat()} "
                f"and {self.ends_at.isoformat()}"
            )
        if self.banner.message and ENDS_AT_PLACEHOLDER in self.banner.message and self.ends_at is None:
            raise ValueError(f"License banner message uses {ENDS_AT_PLACEHOLDER} but the status has no 'ends_at'")
