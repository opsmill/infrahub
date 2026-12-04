from __future__ import annotations

from datetime import datetime, timedelta
from typing import assert_never

from infrahub.license.models import AcceptedValue, Banner, BannerAudience, LicenseState, LicenseStatus

EVALUATION_PERIOD = timedelta(days=30)


def evaluation_status(started_at: datetime, now: datetime) -> LicenseStatus:
    """Return the state at ``now`` of an evaluation that started at ``started_at``; both must be timezone-aware."""
    ends_at = started_at + EVALUATION_PERIOD
    if now < ends_at:
        return LicenseStatus(
            state=LicenseState.EVALUATION,
            accepted=AcceptedValue.EVAL,
            starts_at=started_at,
            ends_at=ends_at,
        )
    return LicenseStatus(
        state=LicenseState.EVALUATION_ENDED,
        accepted=AcceptedValue.EVAL,
        starts_at=started_at,
        ends_at=ends_at,
    )


def banner_for(status: LicenseStatus) -> Banner:
    """Decide who views a license banner."""
    match status.state:
        case LicenseState.EVALUATION_ENDED:
            return Banner(audience=BannerAudience.ALL_USERS)
        case LicenseState.NOT_REQUIRED | LicenseState.LICENSED | LicenseState.EVALUATION | LicenseState.UNKNOWN:
            return Banner(audience=BannerAudience.NONE)
        case _:
            assert_never(status.state)
