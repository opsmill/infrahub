from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

from infrahub.license.models import LicenseStatus, LicenseValidity
from infrahub.log import get_logger

if TYPE_CHECKING:
    from datetime import datetime

    from infrahub.database import InfrahubDatabase

log = get_logger()

UNKNOWN_STATUS = LicenseStatus(status=LicenseValidity.UNKNOWN)


class LicenseService(ABC):
    """Source of the license state, which an edition can replace; callers go through the helpers below."""

    @abstractmethod
    def may_start(self) -> bool:
        """Whether an API server or a task worker may start; reads settings only and writes nothing."""

    @abstractmethod
    async def on_startup(self, db: InfrahubDatabase) -> None:
        """Run when an API server or a task worker starts, after the graph version is validated.

        Each process of an API server runs it at the same time, so it must be safe to run several times at once.
        """

    @abstractmethod
    async def status(self, db: InfrahubDatabase, now: datetime | None = None) -> LicenseStatus:
        """Return the license state at ``now``, defaulting to the current UTC time; writes nothing."""


class LicenseServiceCommunity(LicenseService):
    def may_start(self) -> bool:
        return True

    async def on_startup(self, db: InfrahubDatabase) -> None:
        pass

    async def status(self, db: InfrahubDatabase, now: datetime | None = None) -> LicenseStatus:  # noqa: ARG002
        return LicenseStatus(status=LicenseValidity.NOT_REQUIRED)


class LicenseServiceUnavailable(LicenseService):
    """Stands in for a license service that could not be built: lets every process start and reports the state as unknown."""

    def may_start(self) -> bool:
        return True

    async def on_startup(self, db: InfrahubDatabase) -> None:
        pass

    async def status(self, db: InfrahubDatabase, now: datetime | None = None) -> LicenseStatus:  # noqa: ARG002
        return UNKNOWN_STATUS


def license_allows_start(service: LicenseService) -> bool:
    """Return whether the service lets this process start, counting an error it raises as allowed."""
    try:
        allowed = service.may_start()
    # Top-level boundary: only an explicit refusal stops a process, never a defect in a replaceable service.
    except Exception:
        log.exception("The license service failed to answer whether this process may start; letting it start")
        return True
    if not isinstance(allowed, bool):
        log.error(
            "The license service answered whether this process may start with something other than a boolean; "
            "letting it start",
            returned_type=type(allowed).__name__,
        )
        return True
    return allowed


async def run_license_startup(service: LicenseService, db: InfrahubDatabase) -> None:
    """Run the service's startup step, logging an error it raises instead of raising it."""
    try:
        await service.on_startup(db=db)
    # Top-level boundary: a defect in a replaceable license service must not fail a startup.
    except Exception:
        log.exception("The license service failed its startup step; continuing the startup")


def _is_first_report[T](reported: list[T], item: T) -> bool:
    """Record `item` and return True, or return False when it is already recorded."""
    # Compared by identity, because a class whose metaclass defines equality without a hash cannot be hashed.
    if any(seen is item for seen in reported):
        return False
    reported.append(item)
    return True


class LicenseStatusReader:
    """Reads the license state from a service, reporting an error or a wrong answer as unknown.

    Each exception type and each type of wrong answer is logged the first time this reader meets it, so a process
    that keeps one reader does not log a failing service on every read.
    """

    def __init__(self, service: LicenseService) -> None:
        self._service = service
        self._reported_failure_types: list[type[Exception]] = []
        self._reported_answer_types: list[type] = []

    async def read(self, db: InfrahubDatabase, now: datetime | None = None) -> LicenseStatus:
        try:
            status = await self._service.status(db=db, now=now)
            if isinstance(status, LicenseStatus):
                # A status built or changed without validation would otherwise fail the API response.
                status = LicenseStatus.model_validate(status)
        # Top-level boundary: a defect in a replaceable license service must not fail a startup or a request.
        except Exception as exc:
            if _is_first_report(reported=self._reported_failure_types, item=type(exc)):
                log.exception("The license service failed; reporting the license state as unknown")
            return UNKNOWN_STATUS
        if not isinstance(status, LicenseStatus):
            if _is_first_report(reported=self._reported_answer_types, item=type(status)):
                log.error(
                    "The license service returned something other than a license status; "
                    "reporting the license state as unknown",
                    returned_type=type(status).__name__,
                )
            return UNKNOWN_STATUS
        return status
