from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from infrahub.core.branch.models import Branch
from infrahub.core.constants import BranchSupportType, MetadataOptions
from infrahub.core.grouped_attribute_read import GroupedAttributeReadPolicy
from infrahub.core.manager import NodeManager
from infrahub.core.metadata.model import MetadataQueryOptions
from infrahub.core.node import Node
from infrahub.core.schema.relationship_schema import RelationshipSchema
from infrahub.core.timestamp import Timestamp
from infrahub.database import InfrahubDatabase
from infrahub.exceptions import NodeNotFoundError, ValidationError

from .shared import ErrorIsolatingDataLoader, to_frozen_set

if TYPE_CHECKING:
    from infrahub.core.relationship import Relationship


@dataclass
class GetManyParams:
    branch: Branch | str
    fields: dict | None = None
    at: Timestamp | str | None = None
    include_metadata: MetadataQueryOptions = field(default_factory=MetadataQueryOptions)
    prefetch_relationships: bool = False
    branch_agnostic: bool = False
    raise_on_too_many_peers: bool = True
    attributes_if_valid: frozenset[str] = frozenset()

    def __hash__(self) -> int:
        frozen_fields: frozenset | None = None
        if self.fields:
            frozen_fields = to_frozen_set(self.fields)
        timestamp = Timestamp(self.at)
        branch = self.branch.name if isinstance(self.branch, Branch) else self.branch
        hash_str = "|".join(
            [
                str(hash(frozen_fields)),
                timestamp.to_string(),
                branch,
                str(hash(self.include_metadata)),
                str(self.prefetch_relationships),
                str(self.branch_agnostic),
                str(self.raise_on_too_many_peers),
                str(hash(self.attributes_if_valid)),
            ]
        )
        return hash(hash_str)


class NodeDataLoader(ErrorIsolatingDataLoader[Node | None]):
    def __init__(
        self,
        db: InfrahubDatabase,
        query_params: GetManyParams,
        grouped_attribute_read_policy: GroupedAttributeReadPolicy | None = None,
        *args: Any,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.query_params = query_params
        self.db = db
        self.grouped_attribute_read_policy = grouped_attribute_read_policy

    async def read(self, keys: list[str]) -> Sequence[Node | Exception | None]:
        async with self.db.start_session(read_only=True) as db:
            nodes_by_id = await NodeManager.get_many(
                db=db,
                ids=keys,
                fields=self.query_params.fields,
                at=self.query_params.at,
                branch=self.query_params.branch,
                include_metadata=self.query_params.include_metadata,
                prefetch_relationships=self.query_params.prefetch_relationships,
                branch_agnostic=self.query_params.branch_agnostic,
                grouped_attribute_read_policy=self.grouped_attribute_read_policy,
                raise_on_too_many_peers=self.query_params.raise_on_too_many_peers,
                attributes_if_valid=self.query_params.attributes_if_valid,
            )
        return [nodes_by_id.get(node_id, None) for node_id in keys]


class ComputedLabelDataLoader(NodeDataLoader):
    """Read nodes with the peers from which their `hfid` and their `display_label` are computed.

    The peers of all nodes are read together, for the labels that are requested and have no stored value. The number of
    queries depends on the kinds of the nodes, not on the number of nodes.
    """

    async def read(self, keys: list[str]) -> Sequence[Node | Exception | None]:
        results = dict(zip(keys, await super().read(keys=keys), strict=True))

        nodes_by_relationship: dict[tuple[str, str], list[Node]] = defaultdict(list)
        for node in results.values():
            if isinstance(node, Node):
                labels = node.get_labels_to_compute(fields=self.query_params.fields or {})
                for name in {name for label in labels for name in label.node_relationships}:
                    nodes_by_relationship[node.get_kind(), name].append(node)

        for (_, name), nodes_of_kind in nodes_by_relationship.items():
            results |= await self._read_label_peers(
                nodes=nodes_of_kind, schema=nodes_of_kind[0].get_schema().get_relationship(name=name)
            )
        return [results[key] for key in keys]

    async def _read_label_peers(self, nodes: Sequence[Node], schema: RelationshipSchema) -> dict[str, Exception]:
        """Give each node its peers of one relationship, and return the errors of the nodes whose label has no value."""
        async with self.db.start_session(read_only=True) as db:
            relationships = await NodeManager.query_peers(
                db=db,
                ids=[node.get_id() for node in nodes],
                source_kind=nodes[0].get_kind(),
                schema=schema,
                filters={},
                at=self.query_params.at,
                branch=self.query_params.branch,
            )
        peer_loader = NodeDataLoader(
            db=self.db,
            query_params=GetManyParams(
                branch=self.query_params.branch,
                at=self.query_params.at,
                include_metadata=MetadataQueryOptions.at_every_level(MetadataOptions.LINKED_NODES),
                branch_agnostic=schema.branch is BranchSupportType.AGNOSTIC,
            ),
        )
        peers = await peer_loader.read_each(keys=(relationship.get_peer_id() for relationship in relationships))

        nodes_by_id = {node.get_id(): node for node in nodes}
        relationships_by_node_id: dict[str, list[Relationship]] = {node_id: [] for node_id in nodes_by_id}
        errors: dict[str, Exception] = {}
        for relationship in relationships:
            peer_id = relationship.get_peer_id()
            peer = peers[peer_id]
            if isinstance(peer, Node):
                relationship.set_peer(value=peer)
                relationships_by_node_id[relationship.node_id].append(relationship)
            else:
                errors[relationship.node_id] = peer or NodeNotFoundError(
                    branch_name=nodes_by_id[relationship.node_id].get_branch().name,
                    node_type=schema.peer,
                    identifier=peer_id,
                )

        for node_id, node in nodes_by_id.items():
            try:
                node.get_relationship(schema.name).set_fetched_relationships(relationships_by_node_id[node_id])
            except ValidationError as exc:
                errors[node_id] = exc
        return errors
