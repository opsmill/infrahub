from __future__ import annotations

from infrahub.config import LICENSE_AGREEMENT_ENV_VAR
from infrahub.license.models import LicenseStatus, LicenseValidity
from infrahub.telemetry.models import TelemetryLicenseData


def license_block(status: LicenseStatus) -> TelemetryLicenseData | None:
    """Return the license block of the telemetry snapshot, ``None`` when no license is required."""
    if status.status == LicenseValidity.NOT_REQUIRED:
        return None
    return TelemetryLicenseData(
        status=status.status.value,
        kind=status.kind,
        starts_at=status.starts_at.isoformat() if status.starts_at else None,
        ends_at=status.ends_at.isoformat() if status.ends_at else None,
    )


def license_report_lines(may_start: bool, status: LicenseStatus | None) -> list[str]:
    """Return the license section of the upgrade output, empty when no license is required.

    Args:
        may_start: Whether the license service lets the API servers and task workers start.
        status: The license status; not read, so ``None``, when the start is refused.

    Raises:
        ValueError: When the start is allowed and no license status is given.

    """
    if not may_start:
        return [
            "License agreement: not accepted in the settings of this command",
            f"  The API servers and task workers do not start until {LICENSE_AGREEMENT_ENV_VAR} is set to an "
            "accepted value.",
        ]
    if status is None:
        raise ValueError("The license status is required when the license service allows the start")
    match status.status:
        case LicenseValidity.NOT_REQUIRED:
            return []
        case LicenseValidity.UNKNOWN:
            return ["License: the status could not be determined. Check the logs."]
    lines = [f"License: {status.label or status.status.value}"]
    if status.starts_at is not None:
        lines.append(f"  Starts at {status.starts_at.isoformat()}")
    if status.ends_at is not None:
        lines.append(f"  Ends at {status.ends_at.isoformat()}")
    return lines
