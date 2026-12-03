from __future__ import annotations

import math
from datetime import datetime, timedelta
from typing import assert_never

from infrahub.license.models import AcceptedValue, Banner, BannerAudience, LicenseState, LicenseStatus

EVALUATION_PERIOD = timedelta(days=30)
_ONE_DAY = timedelta(days=1)


def evaluation_status(started_at: datetime, now: datetime) -> LicenseStatus:
    """Return the state at ``now`` of an evaluation that started at ``started_at``; both must be timezone-aware."""
    ends_at = started_at + EVALUATION_PERIOD
    if now < ends_at:
        return LicenseStatus(
            state=LicenseState.EVALUATION,
            accepted=AcceptedValue.EVAL,
            evaluation_starts_at=started_at,
            evaluation_ends_at=ends_at,
            days_remaining=math.ceil((ends_at - now) / _ONE_DAY),
        )
    return LicenseStatus(
        state=LicenseState.EVALUATION_ENDED,
        accepted=AcceptedValue.EVAL,
        evaluation_starts_at=started_at,
        evaluation_ends_at=ends_at,
        days_since_end=(now - ends_at) // _ONE_DAY,
    )


def banner_for(status: LicenseStatus) -> Banner:
    """Decide who views a license banner and whether it can be dismissed."""
    match status.state:
        case LicenseState.EVALUATION_ENDED:
            return Banner(audience=BannerAudience.ALL_USERS, dismissible=False)
        case (
            LicenseState.NOT_REQUIRED | LicenseState.AGREEMENT_ACCEPTED | LicenseState.EVALUATION | LicenseState.UNKNOWN
        ):
            return Banner(audience=BannerAudience.NONE, dismissible=False)
        case _:
            assert_never(status.state)
