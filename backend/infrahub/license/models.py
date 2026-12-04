from __future__ import annotations

from dataclasses import dataclass, fields
from datetime import UTC, datetime
from enum import StrEnum
from typing import assert_never


class LicenseState(StrEnum):
    """The license state of a deployment at a moment in time."""

    NOT_REQUIRED = "not_required"
    LICENSED = "licensed"
    EVALUATION = "evaluation"
    EVALUATION_ENDED = "evaluation_ended"
    UNKNOWN = "unknown"
    """The license service failed, so the state could not be determined."""


class AcceptedValue(StrEnum):
    """A value of the license agreement setting that accepts the agreement."""

    EVAL = "eval"
    YES = "yes"


class BannerAudience(StrEnum):
    NONE = "none"
    ALL_USERS = "all_users"


@dataclass(frozen=True)
class Banner:
    audience: BannerAudience
    dismissible: bool


_DATETIME_FIELDS = ("starts_at", "ends_at")


def _fields_set_in(state: LicenseState) -> list[str]:
    match state:
        case LicenseState.NOT_REQUIRED | LicenseState.UNKNOWN:
            return []
        case LicenseState.LICENSED:
            return ["accepted"]
        case LicenseState.EVALUATION:
            return ["accepted", "days_remaining", "ends_at", "starts_at"]
        case LicenseState.EVALUATION_ENDED:
            return ["accepted", "days_since_end", "ends_at", "starts_at"]
        case _:
            assert_never(state)


@dataclass(frozen=True)
class LicenseStatus:
    """A license state and the details that state carries; raises ValueError on an unknown value, or a missing or extra detail."""

    state: LicenseState
    accepted: AcceptedValue | None = None
    """The accepted value of the license agreement setting; set in every state that accepts it."""

    starts_at: datetime | None = None
    """First instant of the period the state covers, such as the evaluation, in UTC."""

    ends_at: datetime | None = None
    """First instant after that period, in UTC."""

    days_remaining: int | None = None
    """Whole days until that period ends, rounded up; set only before it ends."""

    days_since_end: int | None = None
    """Whole days since that period ended, rounded down; set only once it has ended."""

    def __post_init__(self) -> None:
        # A replacing service may pass plain text; converting it here rejects an unknown value inside the service call.
        object.__setattr__(self, "state", LicenseState(self.state))
        if self.accepted is not None:
            object.__setattr__(self, "accepted", AcceptedValue(self.accepted))
        fields_set = sorted(
            field.name for field in fields(self) if field.name != "state" and getattr(self, field.name) is not None
        )
        fields_required = _fields_set_in(self.state)
        if fields_set != fields_required:
            raise ValueError(f"License status '{self.state}' must set exactly {fields_required}, got {fields_set}")
        for field_name in _DATETIME_FIELDS:
            value = getattr(self, field_name)
            if value is None:
                continue
            if not isinstance(value, datetime) or value.utcoffset() is None:
                raise ValueError(f"License status '{field_name}' must be a timezone-aware datetime, got {value!r}")
            # The dataclass is frozen, so normalizing a field has to bypass its own __setattr__.
            object.__setattr__(self, field_name, value.astimezone(UTC))
