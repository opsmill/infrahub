from collections.abc import Sequence

from infrahub.core.branch import Branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.timestamp import Timestamp
from infrahub.database import InfrahubDatabase
from infrahub.exceptions import NodeNotFoundError

from .size import PREFIX_SPACE_ATTRIBUTES
from .utilization import PrefixUtilizationGetter


class PrefixUtilizationReader:
    """Compute the utilization of several IP prefixes with one utilization query."""

    def __init__(self, db: InfrahubDatabase, node_manager: type[NodeManager]) -> None:
        self.db = db
        self.node_manager = node_manager

    async def read(self, ip_prefixes: Sequence[Node], branch: Branch, at: Timestamp | str | None) -> dict[str, float]:
        """Return the utilization percentage of each prefix by ID, as the prefixes are on the branch at that time.

        Raises:
            NodeNotFoundError: When a prefix that misses an attribute its size depends on does not exist on the
                branch at that time.

        """
        if not ip_prefixes:
            return {}
        async with self.db.start_session(read_only=True) as db:
            sized_prefixes = await self._with_prefix_space_attributes(
                db=db, ip_prefixes=ip_prefixes, branch=branch, at=at
            )
            utilization_getter = PrefixUtilizationGetter(db=db, ip_prefixes=sized_prefixes, branch=branch, at=at)
            return {
                ip_prefix.get_id(): await utilization_getter.get_use_percentage(ip_prefixes=[ip_prefix])
                for ip_prefix in sized_prefixes
            }

    async def _with_prefix_space_attributes(
        self, db: InfrahubDatabase, ip_prefixes: Sequence[Node], branch: Branch, at: Timestamp | str | None
    ) -> list[Node]:
        """Replace each prefix read without an attribute its size depends on by a copy read with all of them.

        An attribute that was not read holds its schema default, which can differ from the stored value.

        Raises:
            NodeNotFoundError: When a prefix to read again does not exist on the branch at that time.

        """
        incomplete_ids = [
            ip_prefix.get_id()
            for ip_prefix in ip_prefixes
            if any(ip_prefix.get_attribute(name=name).id is None for name in PREFIX_SPACE_ATTRIBUTES)
        ]
        if not incomplete_ids:
            return list(ip_prefixes)
        retrieved = await self.node_manager.get_many(
            db=db, ids=incomplete_ids, fields=dict.fromkeys(PREFIX_SPACE_ATTRIBUTES), branch=branch, at=at
        )
        for ip_prefix in ip_prefixes:
            if ip_prefix.get_id() in incomplete_ids and ip_prefix.get_id() not in retrieved:
                raise NodeNotFoundError(
                    node_type=ip_prefix.get_kind(), identifier=ip_prefix.get_id(), branch_name=branch.name
                )
        return [retrieved.get(ip_prefix.get_id(), ip_prefix) for ip_prefix in ip_prefixes]
