from dataclasses import dataclass, field
from typing import Any

from infrahub.core.branch.models import Branch
from infrahub.core.grouped_attribute_read import GroupedAttributeReadPolicy
from infrahub.core.manager import NodeManager
from infrahub.core.metadata.model import MetadataQueryOptions
from infrahub.core.node import Node
from infrahub.core.order import OrderModel
from infrahub.core.relationship.model import Relationship
from infrahub.core.schema.relationship_schema import RelationshipSchema
from infrahub.core.timestamp import Timestamp
from infrahub.database import InfrahubDatabase

from .node import GetManyParams, NodeDataLoader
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
    """Read the relationships of nodes together, then the different peers of these relationships together.

    The error of a peer that cannot be read is raised for each node that leads to it, and for no other node.
    """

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
        self.peer_loader = NodeDataLoader(
            db=db,
            query_params=GetManyParams(
                branch=query_params.branch,
                fields=query_params.fields,
                at=query_params.at,
                include_metadata=query_params.include_metadata,
                branch_agnostic=query_params.branch_agnostic,
            ),
            grouped_attribute_read_policy=grouped_attribute_read_policy,
        )

    async def read(self, keys: list[str]) -> list[list[Relationship] | Exception]:
        async with self.db.start_session(read_only=True) as db:
            relationships = await NodeManager.query_peers(
                db=db,
                ids=keys,
                source_kind=self.query_params.source_kind,
                schema=self.query_params.schema,
                filters=self.query_params.filters,
                at=self.query_params.at,
                branch=self.query_params.branch,
                branch_agnostic=self.query_params.branch_agnostic,
                include_metadata=self.query_params.include_metadata,
                order=self.query_params.order,
            )
        peers = await self.peer_loader.read_each(keys=(relationship.get_peer_id() for relationship in relationships))

        relationships_by_node_id: dict[str, list[Relationship]] = {node_id: [] for node_id in keys}
        errors: dict[str, Exception] = {}
        for relationship in relationships:
            peer_id = relationship.get_peer_id()
            peer = peers[peer_id]
            if isinstance(peer, Node):
                relationship.set_peer(value=peer)
                relationships_by_node_id[relationship.node_id].append(relationship)
            else:
                errors.setdefault(relationship.node_id, peer or KeyError(peer_id))
        return [errors.get(node_id, relationships_by_node_id[node_id]) for node_id in keys]
