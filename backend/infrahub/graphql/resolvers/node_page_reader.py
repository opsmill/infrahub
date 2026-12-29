from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol

from infrahub.core.node.page import NodePage, get_proven_total

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.grouped_attribute_read import GroupedAttributeReadPolicy
    from infrahub.core.manager import NodeManager
    from infrahub.core.metadata.model import MetadataQueryOptions
    from infrahub.core.node import Node
    from infrahub.core.order import OrderModel
    from infrahub.core.query.node import NodeIdentity
    from infrahub.core.schema import MainSchemaTypes
    from infrahub.core.timestamp import Timestamp
    from infrahub.database import InfrahubDatabase


@dataclass(frozen=True)
class NodePageRequest:
    schema: MainSchemaTypes
    branch: Branch
    at: Timestamp | None
    filters: dict[str, Any]
    fields: dict[str, Any]
    include_metadata: MetadataQueryOptions
    offset: int | None
    limit: int | None
    order: OrderModel | None
    partial_match: bool

    @property
    def max_total(self) -> int | None:
        """The largest number of nodes that the filters can match, or None when they set no bound."""
        ids = self.filters.get("ids")
        return None if ids is None else len(set(ids))

    @property
    def may_prove_total(self) -> bool:
        """Whether the page is likely to show the total, so that the read should wait for it before it counts."""
        return not self.limit or bool(self.filters and not self.offset)


@dataclass(frozen=True)
class CountedNodePage[PageItem]:
    nodes: list[PageItem]
    total: int


class NodePageLoader[PageItem](Protocol):
    async def load(self, db: InfrahubDatabase, request: NodePageRequest) -> NodePage[PageItem]: ...


class NodeLoader:
    """Loads the nodes of a page with their fields."""

    def __init__(
        self, node_manager: type[NodeManager], grouped_attribute_read_policy: GroupedAttributeReadPolicy
    ) -> None:
        self._node_manager = node_manager
        self._grouped_attribute_read_policy = grouped_attribute_read_policy

    async def load(self, db: InfrahubDatabase, request: NodePageRequest) -> NodePage[Node]:
        return await self._node_manager.query_page(
            db=db,
            schema=request.schema,
            filters=request.filters or None,
            fields=request.fields,
            include_metadata=request.include_metadata,
            at=request.at,
            branch=request.branch,
            limit=request.limit,
            offset=request.offset,
            partial_match=request.partial_match,
            order=request.order,
            grouped_attribute_read_policy=self._grouped_attribute_read_policy,
        )


class NodeIdentityLoader:
    """Loads the id and the kind of the nodes of a page."""

    def __init__(self, node_manager: type[NodeManager]) -> None:
        self._node_manager = node_manager

    async def load(self, db: InfrahubDatabase, request: NodePageRequest) -> NodePage[NodeIdentity]:
        identities = await self._node_manager.query_identities(
            db=db,
            schema=request.schema,
            filters=request.filters or None,
            at=request.at,
            branch=request.branch,
            limit=request.limit,
            offset=request.offset,
            partial_match=request.partial_match,
            order=request.order,
        )
        return NodePage(nodes=identities, row_count=len(identities))


class NodePageReader[PageItem]:
    """Reads one page of the nodes of a kind, with the number of nodes that match when it is asked for."""

    def __init__(self, db: InfrahubDatabase, node_manager: type[NodeManager], loader: NodePageLoader[PageItem]) -> None:
        self._db = db
        self._node_manager = node_manager
        self._loader = loader

    async def read(self, request: NodePageRequest) -> list[PageItem]:
        page = await self._loader.load(db=self._db, request=request)
        return page.nodes

    async def count(self, request: NodePageRequest) -> int:
        return await self._count(db=self._db, request=request)

    async def read_with_total(self, request: NodePageRequest) -> CountedNodePage[PageItem]:
        if "hfid" in request.filters:
            nodes = await self.read(request=request)
            has_hfid = bool(request.filters["hfid"])
            return CountedNodePage(nodes=nodes, total=len(nodes) if has_hfid else await self.count(request=request))

        if not request.may_prove_total and not self._db.is_transaction:
            return await self._read_and_count_together(request=request)

        page = await self._loader.load(db=self._db, request=request)
        total = get_proven_total(
            offset=request.offset, limit=request.limit, row_count=page.row_count, max_total=request.max_total
        )
        if total is None:
            total = await self.count(request=request)
        return CountedNodePage(nodes=page.nodes, total=total)

    async def _read_and_count_together(self, request: NodePageRequest) -> CountedNodePage[PageItem]:
        count_task = asyncio.create_task(self._count_in_own_session(request=request))
        try:
            page = await self._loader.load(db=self._db, request=request)
            total = await count_task
        finally:
            count_task.cancel()
            # Retrieves the error of a count that fails after the page did, and lets a cancelled count close its session.
            await asyncio.gather(count_task, return_exceptions=True)
        return CountedNodePage(nodes=page.nodes, total=total)

    async def _count_in_own_session(self, request: NodePageRequest) -> int:
        async with self._db.start_session(read_only=True) as db:
            return await self._count(db=db, request=request)

    async def _count(self, db: InfrahubDatabase, request: NodePageRequest) -> int:
        return await self._node_manager.count(
            db=db,
            schema=request.schema,
            filters=request.filters,
            at=request.at,
            branch=request.branch,
            partial_match=request.partial_match,
        )
