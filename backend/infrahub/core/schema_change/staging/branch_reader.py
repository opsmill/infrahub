from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.branch import Branch
from infrahub.core.schema_change.protocols import BranchStateReader

if TYPE_CHECKING:
    from infrahub.database import InfrahubDatabase


class StoredBranchReader(BranchStateReader):
    """Reads a branch from the database, not from the registry of this worker."""

    def __init__(self, db: InfrahubDatabase) -> None:
        self.db = db

    async def get_branch(self, *, name: str) -> Branch:
        """Return the branch with this name.

        Raises:
            BranchNotFoundError: When the database does not hold the branch.

        """
        return await Branch.get_by_name(db=self.db, name=name)
