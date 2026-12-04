from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from infrahub.core.branch import Branch
from infrahub.core.constants import SYSTEM_USER_ID

if TYPE_CHECKING:
    from infrahub.core.schema.manager import SchemaManager
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase


@dataclass(frozen=True)
class RealignedDestination:
    """The destination branch and schema as the database holds them after the realignment."""

    branch: Branch
    schema: SchemaBranch


class DestinationSchemaRealigner:
    """Realigns the schema metadata of a merge destination with its schema in the database after a merge rollback.

    The range rollback reverts versioned edges, but not the schema hash and ``schema_changed_at``, which are plain
    properties of the ``Branch`` vertex.
    """

    def __init__(self, db: InfrahubDatabase, schema_manager: SchemaManager) -> None:
        self.db = db
        self.schema_manager = schema_manager

    async def realign(
        self, *, branch_name: str, captured_schema_changed_at: str | None, user_id: str = SYSTEM_USER_ID
    ) -> RealignedDestination:
        """Recompute the destination hash from its schema in the database, and save it when the stored hash differs.

        After the range rollback, the database holds the schema the merge captured: a stored hash that differs was
        written by the merge, so the captured ``schema_changed_at`` is restored with the recomputed hash.

        Args:
            branch_name: Name of the merge destination.
            captured_schema_changed_at: ``schema_changed_at`` of the destination when the merge captured it.
            user_id: User recorded on the saved branch.

        Returns:
            The destination branch and schema read from the database.

        """
        db_branch = await Branch.get_by_name(db=self.db, name=branch_name)
        db_schema = await self._load_schema(branch=db_branch)
        recomputed_hash = db_schema.get_hash_full()
        if db_branch.schema_hash is None or db_branch.schema_hash.main != recomputed_hash.main:
            db_branch.schema_hash = recomputed_hash
            db_branch.schema_changed_at = captured_schema_changed_at
            await db_branch.save(db=self.db, user_id=user_id)
        return RealignedDestination(branch=db_branch, schema=db_schema)

    async def _load_schema(self, branch: Branch) -> SchemaBranch:
        return await self.schema_manager.load_schema_from_db(db=self.db, branch=branch)
