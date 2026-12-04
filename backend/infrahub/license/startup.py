from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.config import LICENSE_AGREEMENT_ENV_VAR
from infrahub.exceptions import Error
from infrahub.license.reporting import log_license_state
from infrahub.license.service import license_allows_start, read_license_status, run_license_startup

if TYPE_CHECKING:
    from infrahub.database import InfrahubDatabase
    from infrahub.license.service import LicenseService


class LicenseAgreementNotAcceptedError(Error):
    DESCRIPTION: str = "The license agreement is not accepted"

    def __init__(self) -> None:
        self.message = (
            f"The Infrahub license agreement is not accepted. Set {LICENSE_AGREEMENT_ENV_VAR} to an accepted value "
            "on every API server and task worker; they do not start without it."
        )
        super().__init__(self.message)


def ensure_license_allows_start(service: LicenseService) -> None:
    """Stop the start of an API server or a task worker that the license service refuses; reads settings only.

    Raises:
        LicenseAgreementNotAcceptedError: When the license service refuses the start.

    """
    if not license_allows_start(service=service):
        raise LicenseAgreementNotAcceptedError


async def apply_license_at_startup(service: LicenseService, db: InfrahubDatabase) -> None:
    """Run the license service's startup step, then log the license state; raises nothing the service raises."""
    await run_license_startup(service=service, db=db)
    log_license_state(status=await read_license_status(service=service, db=db))
