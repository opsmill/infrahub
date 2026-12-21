from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.tasks.registry import refresh_branches

if TYPE_CHECKING:
    from infrahub.database import InfrahubDatabase


class RegistryBranchRefresher:
    """Bring the branches of the registry, and the schema of a branch whose hash changed, up to the database."""

    def __init__(self, db: InfrahubDatabase) -> None:
        self._db = db

    async def refresh(self) -> None:
        """Add, update or remove the branches of the registry to match the database."""
        await refresh_branches(db=self._db)
