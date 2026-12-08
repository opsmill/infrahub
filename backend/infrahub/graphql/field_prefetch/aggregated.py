from collections.abc import Sequence
from typing import Any

from infrahub.core.branch import Branch
from infrahub.core.node import Node
from infrahub.core.timestamp import Timestamp

from .interface import GraphqlFieldPrefetcher


class AggregatedFieldPrefetcher:
    """Give each prefetcher the nodes of a response whose requested fields it reads."""

    def __init__(self, prefetchers: list[GraphqlFieldPrefetcher]) -> None:
        self.prefetchers = prefetchers

    async def prefetch(
        self, nodes: Sequence[Node], fields: dict[str, Any] | None, branch: Branch, at: Timestamp | str | None
    ) -> None:
        if not fields:
            return
        for prefetcher in self.prefetchers:
            supported = [node for node in nodes if prefetcher.supports(node=node, fields=fields)]
            if supported:
                await prefetcher.prefetch(nodes=supported, branch=branch, at=at)
