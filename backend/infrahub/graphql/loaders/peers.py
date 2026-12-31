from dataclasses import dataclass, field
from typing import Any

from infrahub.core.branch.models import Branch
from infrahub.core.grouped_attribute_read import GroupedAttributeReadPolicy
from infrahub.core.manager import NodeManager
from infrahub.core.metadata.model import MetadataQueryOptions
from infrahub.core.order import OrderModel
from infrahub.core.relationship.model import Relationship
from infrahub.core.schema.relationship_schema import RelationshipSchema
from infrahub.core.timestamp import Timestamp
from infrahub.database import InfrahubDatabase

from .shared import ErrorIsolatingDataLoader, to_frozen_set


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


class PeerRelationshipsDataLoader(ErrorIsolatingDataLoader[list[Relationship]]):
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

    async def read(self, keys: list[str]) -> list[list[Relationship] | KeyError]:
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
                raise_on_missing_peer=False,
            )
        peer_rels_by_node_id: dict[str, list[Relationship]] = {}
        errors: dict[str, KeyError] = {}
        for rel in peer_rels:
            node_id = rel.node_id
            if node_id not in peer_rels_by_node_id:
                peer_rels_by_node_id[node_id] = []
            peer_rels_by_node_id[node_id].append(rel)
            if rel.get_peer_in_hand() is None:
                errors.setdefault(node_id, KeyError(rel.get_peer_id()))

        results = peer_rels_by_node_id | errors
        return [results.get(node_id, []) for node_id in keys]
