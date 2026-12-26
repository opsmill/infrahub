import asyncio
from collections.abc import Hashable
from dataclasses import dataclass, field
from typing import Any

from aiodataloader import DataLoader
from neo4j.exceptions import SessionExpired, TransientError

from infrahub.core.branch.models import Branch
from infrahub.core.grouped_attribute_read import GroupedAttributeReadPolicy
from infrahub.core.manager import NodeManager
from infrahub.core.metadata.model import MetadataQueryOptions
from infrahub.core.order import OrderModel
from infrahub.core.relationship.model import Relationship
from infrahub.core.schema.relationship_schema import RelationshipSchema
from infrahub.core.timestamp import Timestamp
from infrahub.database import InfrahubDatabase
from infrahub.exceptions import DatabaseError, QueryTimeoutError
from infrahub.log import get_logger
from infrahub.utilities.chunks import chunked

from .shared import to_frozen_set

log = get_logger()

PEER_COUNT_PARALLEL_READS = 4


def peer_count_filter_key(value: Any) -> Hashable:
    if isinstance(value, dict):
        return frozenset((key, peer_count_filter_key(item)) for key, item in value.items())
    if isinstance(value, list):
        return tuple(peer_count_filter_key(item) for item in value)
    return type(value), value


@dataclass
class QueryPeerParams:
    branch: Branch | str
    source_kind: str
    schema: RelationshipSchema
    filters: dict[str, Any]
    fields: dict | None = None
    at: Timestamp | str | None = None
    branch_agnostic: bool = False
    include_metadata: MetadataQueryOptions = field(default_factory=MetadataQueryOptions)
    order: OrderModel | None = None

    def __hash__(self) -> int:
        frozen_fields: frozenset | None = None
        if self.fields:
            frozen_fields = to_frozen_set(self.fields)
        frozen_filters = to_frozen_set(self.filters)
        timestamp = Timestamp(self.at)
        branch = self.branch.name if isinstance(self.branch, Branch) else self.branch
        hash_str = "|".join(
            [
                str(hash(frozen_fields)),
                str(hash(frozen_filters)),
                timestamp.to_string(),
                branch,
                self.schema.name,
                str(self.source_kind),
                str(self.branch_agnostic),
                str(hash(self.include_metadata)),
                str(hash(self.order)) if self.order is not None else "",
            ]
        )
        return hash(hash_str)


class PeerRelationshipsDataLoader(DataLoader[str, list[Relationship]]):
    def __init__(
        self,
        db: InfrahubDatabase,
        query_params: QueryPeerParams,
        grouped_attribute_read_policy: GroupedAttributeReadPolicy,
        *args: Any,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.query_params = query_params
        self.db = db
        self.grouped_attribute_read_policy = grouped_attribute_read_policy

    async def batch_load_fn(self, keys: list[Any]) -> list[list[Relationship]]:
        async with self.db.start_session(read_only=True) as db:
            peer_rels = await NodeManager.query_peers(
                db=db,
                ids=keys,
                source_kind=self.query_params.source_kind,
                schema=self.query_params.schema,
                filters=self.query_params.filters,
                fields=self.query_params.fields,
                at=self.query_params.at,
                branch=self.query_params.branch,
                branch_agnostic=self.query_params.branch_agnostic,
                include_metadata=self.query_params.include_metadata,
                fetch_peers=True,
                order=self.query_params.order,
                grouped_attribute_read_policy=self.grouped_attribute_read_policy,
            )
        peer_rels_by_node_id: dict[str, list[Relationship]] = {}
        for rel in peer_rels:
            node_id = rel.node_id
            if node_id not in peer_rels_by_node_id:
                peer_rels_by_node_id[node_id] = []
            peer_rels_by_node_id[node_id].append(rel)

        results = []
        for node_id in keys:
            results.append(peer_rels_by_node_id.get(node_id, []))
        return results


class PeerCountDataLoader:
    def __init__(
        self,
        db: InfrahubDatabase,
        query_params: QueryPeerParams,
        chunk_size: int,
        parallel_reads: int,
    ) -> None:
        self.db = db
        self.query_params = query_params
        self.chunk_size = chunk_size
        self.parallel_reads = parallel_reads
        self._pending: list[tuple[list[str], asyncio.Future[int]]] = []

    async def load_count(self, ids: list[str]) -> int:
        future: asyncio.Future[int] = asyncio.get_running_loop().create_future()
        batch = self._pending
        batch.append((ids, future))
        if len(batch) == 1:
            try:
                # Let sibling resolvers join, then run the batch in this resolver's task.
                await asyncio.sleep(0)
                self._pending = []
                await self._dispatch(batch)
            except asyncio.CancelledError:
                if self._pending is batch:
                    self._pending = []
                for _, waiter in batch:
                    waiter.cancel()
                raise
            except Exception as exc:  # noqa: BLE001
                # Deliver unexpected failures to GraphQL rather than stranding sibling futures.
                for _, waiter in batch:
                    if not waiter.done():
                        waiter.set_exception(exc)
        return await future

    async def _dispatch(self, batch: list[tuple[list[str], asyncio.Future[int]]]) -> None:
        keys = list(dict.fromkeys(key for ids, waiter in batch if not waiter.cancelled() for key in ids))
        semaphore = asyncio.Semaphore(self.parallel_reads)
        counts: dict[str, int] = {}
        errors: dict[str, Exception] = {}

        async def count_chunk(ids_batch: list[str]) -> None:
            async with semaphore:
                try:
                    async with self.db.start_session(read_only=True) as db:
                        counts.update(
                            await NodeManager.count_peers_by_source(
                                db=db,
                                ids=ids_batch,
                                source_kind=self.query_params.source_kind,
                                schema=self.query_params.schema,
                                filters=self.query_params.filters,
                                at=self.query_params.at,
                                branch=self.query_params.branch,
                                branch_agnostic=self.query_params.branch_agnostic,
                            )
                        )
                except (QueryTimeoutError, TransientError, DatabaseError, SessionExpired) as exc:
                    log.warning(
                        "Grouped relationship count failed",
                        relationship=self.query_params.schema.name,
                        ids=len(ids_batch),
                        error=str(exc),
                    )
                    errors.update(dict.fromkeys(ids_batch, exc))

        await asyncio.gather(*(count_chunk(ids_batch) for ids_batch in chunked(keys, self.chunk_size)))

        for ids, waiter in batch:
            if waiter.done():
                continue
            error = next((errors[key] for key in ids if key in errors), None)
            if error is None:
                waiter.set_result(sum(counts.get(key, 0) for key in ids))
            else:
                waiter.set_exception(error)
