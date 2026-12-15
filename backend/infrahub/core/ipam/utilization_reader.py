from collections.abc import Sequence

from infrahub.core.branch import Branch
from infrahub.core.manager import NodeManager
from infrahub.core.timestamp import Timestamp
from infrahub.database import InfrahubDatabase

from .size import PREFIX_SPACE_ATTRIBUTES
from .utilization import PrefixUtilizationGetter


class PrefixUtilizationReader:
    """Compute the utilization of several IP prefixes with one utilization query."""

    def __init__(self, db: InfrahubDatabase, node_manager: type[NodeManager]) -> None:
        self.db = db
        self.node_manager = node_manager

    async def read(self, prefix_ids: Sequence[str], branch: Branch, at: Timestamp | None) -> dict[str, float]:
        """Return the utilization percentage, by ID, of the prefixes that exist on the branch at that time."""
        if not prefix_ids:
            return {}
        async with self.db.start_session(read_only=True) as db:
            ip_prefixes = await self.node_manager.get_many(
                db=db, ids=list(prefix_ids), fields=dict.fromkeys(PREFIX_SPACE_ATTRIBUTES), branch=branch, at=at
            )
            utilization_getter = PrefixUtilizationGetter(
                db=db, ip_prefixes=list(ip_prefixes.values()), branch=branch, at=at
            )
            return {
                prefix_id: await utilization_getter.get_use_percentage(ip_prefixes=[ip_prefix])
                for prefix_id, ip_prefix in ip_prefixes.items()
            }
