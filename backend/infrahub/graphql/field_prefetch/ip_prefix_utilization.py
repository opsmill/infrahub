from collections.abc import Sequence
from typing import Any

from infrahub.core.branch import Branch
from infrahub.core.ipam.utilization_reader import PrefixUtilizationReader
from infrahub.core.node import Node
from infrahub.core.node.ipam import BuiltinIPPrefix
from infrahub.core.timestamp import Timestamp

from .interface import GraphqlFieldPrefetcher


class IPPrefixUtilizationPrefetcher(GraphqlFieldPrefetcher):
    """Compute the utilization of the IP prefixes that request it with one read, and give each prefix its value."""

    def __init__(self, reader: PrefixUtilizationReader) -> None:
        self.reader = reader

    def supports(self, node: Node, fields: dict[str, Any]) -> bool:
        return "utilization" in fields and isinstance(node, BuiltinIPPrefix)

    async def prefetch(self, nodes: Sequence[Node], branch: Branch, at: Timestamp | str | None) -> None:
        ip_prefixes = [node for node in nodes if isinstance(node, BuiltinIPPrefix)]
        utilization_by_id = await self.reader.read(ip_prefixes=ip_prefixes, branch=branch, at=at)
        for ip_prefix in ip_prefixes:
            ip_prefix.set_utilization(utilization=utilization_by_id[ip_prefix.get_id()])
