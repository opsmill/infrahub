from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.protocols import CoreProposedChange
from infrahub.proposed_change.constants import ProposedChangeState

if TYPE_CHECKING:
    from infrahub.core.manager import NodeManager
    from infrahub.database import InfrahubDatabase


class OpenProposedChangeReader:
    """Find the open proposed changes of a source branch."""

    def __init__(self, db: InfrahubDatabase, node_manager: type[NodeManager]) -> None:
        self.db = db
        self.node_manager = node_manager

    async def find_open_ids(self, *, source_branch: str) -> list[str]:
        """Return the IDs of the open proposed changes whose source branch has this name, in ascending order."""
        proposed_changes = await self.node_manager.query(
            db=self.db,
            schema=CoreProposedChange,
            filters={"source_branch__value": source_branch, "state__value": ProposedChangeState.OPEN.value},
            fields={"id": None},
        )
        return sorted(proposed_change.id for proposed_change in proposed_changes)
