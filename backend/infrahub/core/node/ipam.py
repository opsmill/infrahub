from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.ipam.size import PREFIX_SPACE_ATTRIBUTES, get_prefix_space
from infrahub.core.ipam.utilization import PrefixUtilizationGetter
from infrahub.core.manager import NodeManager
from infrahub.exceptions import NodeNotFoundError

from . import Node

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.database import InfrahubDatabase


class BuiltinIPPrefix(Node):
    _utilization: float | None = None

    @classmethod
    async def prefetch_graphql_fields(cls, db: InfrahubDatabase, nodes: Sequence[Node], fields: dict | None) -> None:
        if not fields or "utilization" not in fields:
            return
        ip_prefixes = [node for node in nodes if isinstance(node, BuiltinIPPrefix) and node._utilization is None]
        await cls._load_utilization(db=db, ip_prefixes=ip_prefixes)

    async def to_graphql(
        self,
        db: InfrahubDatabase,
        fields: dict | None = None,
        related_node_ids: set | None = None,
        filter_sensitive: bool = False,
        permissions: dict | None = None,  # noqa: ARG002
        include_properties: bool = True,
    ) -> dict:
        response = await super().to_graphql(
            db,
            fields=fields,
            related_node_ids=related_node_ids,
            filter_sensitive=filter_sensitive,
            include_properties=include_properties,
        )

        if fields:
            for read_only_attr in ["netmask", "hostmask", "network_address", "broadcast_address"]:
                if read_only_attr in fields:
                    response[read_only_attr] = {"value": getattr(self.prefix, read_only_attr)}  # type: ignore[attr-defined,has-type]

            if "utilization" in fields:
                utilization = self._utilization
                if utilization is None:
                    utilization = (await self._load_utilization(db=db, ip_prefixes=[self]))[self.get_id()]
                response["utilization"] = {"value": int(utilization)}

        return response

    async def get_resource_weight(self, db: InfrahubDatabase) -> int:
        await self._load_prefix_space_attributes(db=db, ip_prefixes=[self])
        return get_prefix_space(self)

    @classmethod
    async def _load_utilization(cls, db: InfrahubDatabase, ip_prefixes: Sequence[BuiltinIPPrefix]) -> dict[str, float]:
        """Compute the utilization of the prefixes with one query per branch, keep it on each prefix and return it by ID."""
        utilization_by_id: dict[str, float] = {}
        for branch_prefixes in _group_by_branch_and_time(ip_prefixes=ip_prefixes):
            await cls._load_prefix_space_attributes(db=db, ip_prefixes=branch_prefixes)
            utilization_getter = PrefixUtilizationGetter(
                db=db, ip_prefixes=list(branch_prefixes), branch=branch_prefixes[0]._branch
            )
            for ip_prefix in branch_prefixes:
                ip_prefix._utilization = await utilization_getter.get_use_percentage(ip_prefixes=[ip_prefix])
                utilization_by_id[ip_prefix.get_id()] = ip_prefix._utilization
        return utilization_by_id

    @classmethod
    async def _load_prefix_space_attributes(cls, db: InfrahubDatabase, ip_prefixes: Sequence[BuiltinIPPrefix]) -> None:
        """Load the attributes that the usable address count depends on, when the query did not load them.

        An attribute that was not loaded holds its schema default, which can differ from the stored value.

        Raises:
            NodeNotFoundError: When a prefix does not exist on its branch at its time.

        """
        for branch_prefixes in _group_by_branch_and_time(ip_prefixes=ip_prefixes):
            missing_by_id = {
                ip_prefix.get_id(): [
                    name for name in PREFIX_SPACE_ATTRIBUTES if ip_prefix.get_attribute(name=name).id is None
                ]
                for ip_prefix in branch_prefixes
            }
            missing_names = {name for names in missing_by_id.values() for name in names}
            if not missing_names:
                continue
            retrieved = await NodeManager.get_many(
                db=db,
                ids=[node_id for node_id, names in missing_by_id.items() if names],
                fields=dict.fromkeys(missing_names),
                branch=branch_prefixes[0]._branch,
                at=branch_prefixes[0]._at,
            )
            for ip_prefix in branch_prefixes:
                names = missing_by_id[ip_prefix.get_id()]
                if not names:
                    continue
                retrieved_prefix = retrieved.get(ip_prefix.get_id())
                if retrieved_prefix is None:
                    raise NodeNotFoundError(
                        node_type=ip_prefix.get_kind(),
                        identifier=ip_prefix.get_id(),
                        branch_name=ip_prefix._branch.name,
                    )
                for name in names:
                    setattr(ip_prefix, name, retrieved_prefix.get_attribute(name=name))


def _group_by_branch_and_time(ip_prefixes: Sequence[BuiltinIPPrefix]) -> list[list[BuiltinIPPrefix]]:
    groups: dict[tuple[str, str], list[BuiltinIPPrefix]] = {}
    for ip_prefix in ip_prefixes:
        groups.setdefault((ip_prefix._branch.name, ip_prefix._at.to_string()), []).append(ip_prefix)
    return list(groups.values())
