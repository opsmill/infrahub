from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.license.service import LicenseService

if TYPE_CHECKING:
    from datetime import datetime

    from infrahub.database import InfrahubDatabase
    from infrahub.license.models import LicenseStatus


class RecordingLicenseService(LicenseService):
    """Answers with a fixed start decision and a fixed status, and records each startup step and status read."""

    def __init__(self, status: LicenseStatus, allows_start: bool = True) -> None:
        self._status = status
        self._allows_start = allows_start
        self.startup_runs: list[InfrahubDatabase] = []
        self.requested_at: list[datetime | None] = []

    def may_start(self) -> bool:
        return self._allows_start

    async def on_startup(self, db: InfrahubDatabase) -> None:
        self.startup_runs.append(db)

    async def status(self, db: InfrahubDatabase, now: datetime | None = None) -> LicenseStatus:
        self.requested_at.append(now)
        return self._status


class FailingLicenseService(LicenseService):
    """Raises from every method, as a defective license service would."""

    def __init__(self, error_type: type[Exception] = RuntimeError) -> None:
        self._error_type = error_type

    def may_start(self) -> bool:
        raise self._error_type("license start check failure")

    async def on_startup(self, db: InfrahubDatabase) -> None:
        raise self._error_type("license startup step failure")

    async def status(self, db: InfrahubDatabase, now: datetime | None = None) -> LicenseStatus:
        raise self._error_type(f"license status failure at {now}")
