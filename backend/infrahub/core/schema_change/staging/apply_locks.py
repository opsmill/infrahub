from __future__ import annotations

from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

from infrahub.core.schema_change.constants import (
    SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE,
    SCHEMA_CHANGE_STAGED_IMPACT_LOCK_NAMESPACE,
)

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from infrahub.lock import InfrahubLockRegistry


class StagedApplyLocks:
    """Holds the locks of the apply of the schema change staged on a branch, in the order that keeps it from a deadlock.

    A calculation of the impact holds the impact lock of the branch, then waits for the schema lock of its worker. The
    apply takes the impact lock first, so it never holds the schema lock while it waits for the impact lock, and the
    calculation that the apply runs inline enters the impact lock again. The apply asks for the impact lock with the
    time to live and the renewal of a calculation, because the registry refuses one lock asked for with two.
    """

    def __init__(self, *, lock_registry: InfrahubLockRegistry, impact_lock_ttl_seconds: int) -> None:
        self.lock_registry = lock_registry
        self.impact_lock_ttl_seconds = impact_lock_ttl_seconds

    @asynccontextmanager
    async def hold(self, *, branch_name: str) -> AsyncGenerator[None]:
        """Hold the impact lock of the branch, then its apply lock, then the global schema lock, until the block ends."""
        impact_lock = self.lock_registry.get(
            name=branch_name,
            namespace=SCHEMA_CHANGE_STAGED_IMPACT_LOCK_NAMESPACE,
            ttl=self.impact_lock_ttl_seconds,
            renew=True,
        )
        apply_lock = self.lock_registry.get(name=branch_name, namespace=SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE)
        async with impact_lock, apply_lock, self.lock_registry.global_schema_lock():
            yield
