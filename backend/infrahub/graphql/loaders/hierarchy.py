from dataclasses import dataclass, field
from typing import Any

from aiodataloader import DataLoader

from infrahub.core.branch.models import Branch
from infrahub.core.constants import RelationshipHierarchyDirection
from infrahub.core.manager import NodeManager
from infrahub.core.metadata.model import MetadataQueryOptions
from infrahub.core.node import Node
from infrahub.core.order import OrderModel
from infrahub.core.schema import NodeSchema
from infrahub.core.timestamp import Timestamp
from infrahub.database import InfrahubDatabase
from infrahub.graphql.field_prefetch.aggregated import AggregatedFieldPrefetcher

from .shared import to_frozen_set


@dataclass
class QueryHierarchyParams:
    branch: Branch
    direction: RelationshipHierarchyDirection
    node_schema: NodeSchema
    filters: dict[str, Any]
    fields: dict | None = None
    at: Timestamp | str | None = None
    include_metadata: MetadataQueryOptions = field(default_factory=MetadataQueryOptions)
    order: OrderModel | None = None

    def __hash__(self) -> int:
        frozen_fields: frozenset | None = None
        if self.fields:
            frozen_fields = to_frozen_set(self.fields)
        frozen_filters = to_frozen_set(self.filters)
        hash_str = "|".join(
            [
                str(hash(frozen_fields)),
                str(hash(frozen_filters)),
                Timestamp(self.at).to_string(),
                self.branch.name,
                self.direction.value,
                self.node_schema.kind,
                str(hash(self.include_metadata)),
                str(hash(self.order)) if self.order is not None else "",
            ]
        )
        return hash(hash_str)


class HierarchyDataLoader(DataLoader[str, list[Node]]):
    """Read the ancestors or the descendants of all the nodes requested in the same pass with one query."""

    def __init__(
        self,
        db: InfrahubDatabase,
        query_params: QueryHierarchyParams,
        field_prefetcher: AggregatedFieldPrefetcher,
        *args: Any,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.query_params = query_params
        self.db = db
        self.field_prefetcher = field_prefetcher

    async def batch_load_fn(self, keys: list[Any]) -> list[list[Node]]:
        async with self.db.start_session(read_only=True) as db:
            peers_by_node_id = await NodeManager.query_hierarchies(
                db=db,
                ids=list(keys),
                direction=self.query_params.direction,
                node_schema=self.query_params.node_schema,
                filters=self.query_params.filters,
                include_metadata=self.query_params.include_metadata,
                fields=self.query_params.fields,
                at=self.query_params.at,
                branch=self.query_params.branch,
                order=self.query_params.order,
            )
        unique_peers = list({id(peer): peer for peers in peers_by_node_id.values() for peer in peers}.values())
        await self.field_prefetcher.prefetch(
            nodes=unique_peers,
            fields=self.query_params.fields,
            branch=self.query_params.branch,
            at=self.query_params.at,
        )
        return [peers_by_node_id.get(node_id, []) for node_id in keys]
