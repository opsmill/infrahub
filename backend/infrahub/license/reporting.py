from __future__ import annotations

from typing import TYPE_CHECKING, assert_never

from infrahub.license.models import LicenseState
from infrahub.log import get_logger

if TYPE_CHECKING:
    from infrahub.license.models import LicenseStatus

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
