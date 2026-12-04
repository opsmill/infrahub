from __future__ import annotations

from datetime import datetime, timedelta
from typing import assert_never

from infrahub.config import LICENSE_AGREEMENT_ENV_VAR
from infrahub.license.models import AcceptedValue, LicenseState, LicenseStatus
from infrahub.log import get_logger
from infrahub.telemetry.models import TelemetryLicenseData

log = get_logger()


def _log_fields(status: LicenseStatus) -> dict[str, str | int]:
    fields: dict[str, str | int] = {"license_state": status.state.value}
    if status.accepted is not None:
        fields["license_accepted"] = status.accepted.value
    if status.evaluation_starts_at is not None:
        fields["license_evaluation_starts_at"] = status.evaluation_starts_at.isoformat()
    if status.evaluation_ends_at is not None:
        fields["license_evaluation_ends_at"] = status.evaluation_ends_at.isoformat()
    if status.days_remaining is not None:
        fields["license_days_remaining"] = status.days_remaining
    if status.days_since_end is not None:
        fields["license_days_since_end"] = status.days_since_end
    return fields


def log_license_state(status: LicenseStatus) -> None:
    """Log the license state as one line, at INFO, WARNING or ERROR by urgency."""
    fields = _log_fields(status=status)
    match status.state:
        case LicenseState.NOT_REQUIRED:
            log.info("No license is required for this deployment", **fields)
        case LicenseState.AGREEMENT_ACCEPTED:
            log.info("The license agreement is accepted", **fields)
        case LicenseState.EVALUATION:
            log.info("Evaluation in progress", **fields)
        case LicenseState.EVALUATION_ENDED:
            log.warning("The evaluation has ended; every user views a banner", **fields)
        case LicenseState.UNKNOWN:
            log.error("The license state could not be determined; see the error logged before", **fields)
        case _:
            assert_never(status.state)


def license_block(status: LicenseStatus) -> TelemetryLicenseData | None:
    """Return the license block of the telemetry snapshot, ``None`` when no license agreement is required."""
    if status.state == LicenseState.NOT_REQUIRED:
        return None
    return TelemetryLicenseData(
        state=status.state.value,
        accepted=status.accepted.value if status.accepted is not None else None,
        evaluation_starts_at=status.evaluation_starts_at.isoformat() if status.evaluation_starts_at else None,
        evaluation_ends_at=status.evaluation_ends_at.isoformat() if status.evaluation_ends_at else None,
    )


# The end of an evaluation is the first instant after it, so the instant one microsecond before is the last one covered.
_ONE_MICROSECOND = timedelta(microseconds=1)


def license_report_lines(may_start: bool, status: LicenseStatus | None) -> list[str]:
    """Return the license section of the upgrade output, empty when no license agreement is required.

    Args:
        may_start: Whether the license service lets the API servers and task workers start.
        status: The license state; not read, so ``None``, when the start is refused.

    Raises:
        ValueError: When the start is allowed and no license state is given.

    """
    if not may_start:
        return [
            "License agreement: not accepted in the settings of this command",
            f"  The API servers and task workers do not start until {LICENSE_AGREEMENT_ENV_VAR} is set to an "
            "accepted value.",
        ]
    if status is None:
        raise ValueError("The license state is required when the license service allows the start")
    return _state_lines(status=status)


def _state_lines(status: LicenseStatus) -> list[str]:
    match status:
        case LicenseStatus(state=LicenseState.NOT_REQUIRED):
            return []
        case LicenseStatus(state=LicenseState.UNKNOWN):
            return ["License: the state could not be determined. Check the logs."]
        case LicenseStatus(state=LicenseState.AGREEMENT_ACCEPTED, accepted=AcceptedValue() as accepted):
            return [_accepted_line(accepted=accepted)]
        case LicenseStatus(
            state=LicenseState.EVALUATION,
            accepted=AcceptedValue() as accepted,
            evaluation_ends_at=datetime() as ends_at,
            days_remaining=int() as days,
        ):
            return [
                _accepted_line(accepted=accepted),
                f"  Evaluation ends on {_last_covered_day(ends_at=ends_at)}, {_day_count(days)} left.",
            ]
        case LicenseStatus(
            state=LicenseState.EVALUATION_ENDED,
            accepted=AcceptedValue() as accepted,
            evaluation_ends_at=datetime() as ends_at,
            days_since_end=int() as days,
        ):
            since = "less than a day ago" if days == 0 else f"{_day_count(days)} ago"
            return [
                _accepted_line(accepted=accepted),
                f"  Evaluation ended on {_last_covered_day(ends_at=ends_at)}, {since}. Every user views a banner.",
            ]
    # The status constructor guarantees that each state carries the details matched above.
    raise AssertionError(f"License status in state '{status.state.value}' lacks the details its state carries")


def _accepted_line(accepted: AcceptedValue) -> str:
    return f"License agreement: accepted ({accepted.value}) in the settings of this command"


def _last_covered_day(ends_at: datetime) -> str:
    return (ends_at - _ONE_MICROSECOND).date().isoformat()


def _day_count(days: int) -> str:
    return f"{days} day" if days == 1 else f"{days} days"
