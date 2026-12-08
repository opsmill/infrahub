from abc import ABC, abstractmethod
from collections.abc import Sequence
from typing import Any

from infrahub.core.branch import Branch
from infrahub.core.node import Node
from infrahub.core.timestamp import Timestamp


class GraphqlFieldPrefetcher(ABC):
    """Read a requested field for several nodes at once, before each node renders it."""

    @abstractmethod
    def supports(self, node: Node, fields: dict[str, Any]) -> bool:
        """Whether the fields request, for this node, the field this prefetcher reads."""

    @abstractmethod
    async def prefetch(self, nodes: Sequence[Node], branch: Branch, at: Timestamp | str | None) -> None:
        """Read the field for the nodes it supports, as they are on the branch at the time they were read at."""
