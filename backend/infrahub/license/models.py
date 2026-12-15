from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Self

from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator

ENDS_AT_PLACEHOLDER = "{ends_at}"


def _require_non_blank(value: str) -> str:
    if not value.strip():
        raise ValueError("must not be blank")
    return value


NonBlankText = Annotated[str, AfterValidator(_require_non_blank)]

# A replacing service builds these models, so a misspelled field or a value of another type, such as text for a
# date, is rejected.
_REPLACING_SERVICE_INPUT = ConfigDict(frozen=True, strict=True, extra="forbid", revalidate_instances="always")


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


class BannerLink(BaseModel):
    model_config = _REPLACING_SERVICE_INPUT

    label: NonBlankText
    href: NonBlankText


class Banner(BaseModel):
    model_config = _REPLACING_SERVICE_INPUT

    audience: Annotated[BannerAudience, Field(strict=False)] = BannerAudience.NONE
    """Accepts the text of a value too, which a replacing service may pass."""

    message: str | None = None
    """Text of the banner; it may contain `{ends_at}`, which the UI shows as a date in the viewer's time zone."""

    link: BannerLink | None = None

    @model_validator(mode="after")
    def _require_a_message_for_an_audience(self) -> Self:
        if self.audience is not BannerAudience.NONE and not (self.message and self.message.strip()):
            raise ValueError(f"License banner for audience '{self.audience}' must have a message")
        return self


class LicenseStatus(BaseModel):
    """The license of a deployment as a license service reports it.

    Raises `pydantic.ValidationError`, a `ValueError`, on a value the API cannot show. The backend decides nothing
    from `kind` or `label` and only copies them to its outputs, so a replacing service can add a situation without a
    backend change.
    """

    model_config = _REPLACING_SERVICE_INPUT

    status: Annotated[LicenseValidity, Field(strict=False)]
    """Accepts the text of a value too, which a replacing service may pass."""

    kind: str | None = None
    """Machine-readable name of the situation, such as an evaluation; sent with telemetry."""

    label: str | None = None
    """Name of the situation for the UI and the upgrade output."""

    starts_at: AwareDatetime | None = None
    """First instant of the current evaluation or license, in UTC."""

    ends_at: AwareDatetime | None = None
    """First instant after it, in UTC."""

    banner: Banner = Field(default_factory=Banner)

    @field_validator("starts_at", "ends_at")
    @classmethod
    def _store_in_utc(cls, value: datetime | None) -> datetime | None:
        return value.astimezone(UTC) if value is not None else None

    @model_validator(mode="after")
    def _require_a_consistent_period_and_banner(self) -> Self:
        if self.starts_at is not None and self.ends_at is not None and self.ends_at <= self.starts_at:
            raise ValueError(
                f"License status 'ends_at' must be after 'starts_at', got {self.starts_at.isoformat()} "
                f"and {self.ends_at.isoformat()}"
            )
        if self.banner.message and ENDS_AT_PLACEHOLDER in self.banner.message and self.ends_at is None:
            raise ValueError(f"License banner message uses {ENDS_AT_PLACEHOLDER} but the status has no 'ends_at'")
        return self
