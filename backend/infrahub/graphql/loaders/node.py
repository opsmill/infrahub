from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

from infrahub.core.branch.models import Branch
from infrahub.core.constants import BranchSupportType, MetadataOptions
from infrahub.core.manager import NodeManager
from infrahub.core.metadata.model import MetadataQueryOptions
from infrahub.core.node import Node
from infrahub.core.schema.relationship_schema import RelationshipSchema
from infrahub.core.timestamp import Timestamp
from infrahub.database import InfrahubDatabase
from infrahub.exceptions import NodeNotFoundError, ValidationError

from .shared import ErrorIsolatingDataLoader, to_frozen_set


@dataclass
class GetManyParams:
    branch: Branch | str
    fields: dict | None = None
    at: Timestamp | str | None = None
    include_metadata: MetadataQueryOptions = field(default_factory=MetadataQueryOptions)
    prefetch_relationships: bool = False
    branch_agnostic: bool = False
    raise_on_too_many_peers: bool = True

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
            ]
        )
        return hash(hash_str)


class NodeDataLoader(ErrorIsolatingDataLoader[Node | None]):
    def __init__(self, db: InfrahubDatabase, query_params: GetManyParams, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.query_params = query_params
        self.db = db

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
                raise_on_too_many_peers=self.query_params.raise_on_too_many_peers,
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
                for name in node.get_relationship_names_to_compute_labels(fields=self.query_params.fields or {}):
                    nodes_by_relationship[node.get_kind(), name].append(node)

        async with self.db.start_session(read_only=True) as db:
            for (_, name), nodes_of_kind in nodes_by_relationship.items():
                results |= await self._read_label_peers(
                    db=db, nodes=nodes_of_kind, schema=nodes_of_kind[0].get_schema().get_relationship(name=name)
                )
        return [results[key] for key in keys]

    async def _read_label_peers(
        self, db: InfrahubDatabase, nodes: Iterable[Node], schema: RelationshipSchema
    ) -> dict[str, Exception]:
        """Give each node its peers of one relationship, and return the errors of the nodes whose label has no value."""
        nodes_by_id = {node.get_id(): node for node in nodes}
        relationships = await NodeManager.query_peers(
            db=db,
            ids=list(nodes_by_id),
            source_kind=next(iter(nodes_by_id.values())).get_kind(),
            schema=schema,
            filters={},
            at=self.query_params.at,
            branch=self.query_params.branch,
        )
        peer_ids: dict[str, list[str]] = {node_id: [] for node_id in nodes_by_id}
        for relationship in relationships:
            peer_ids[relationship.node_id].append(relationship.get_peer_id())
        peers = await NodeManager.get_many(
            db=db,
            ids=list({peer_id for ids in peer_ids.values() for peer_id in ids}),
            at=self.query_params.at,
            branch=self.query_params.branch,
            include_metadata=MetadataOptions.LINKED_NODES,
            branch_agnostic=schema.branch is BranchSupportType.AGNOSTIC,
        )

        errors: dict[str, Exception] = {}
        for node_id, node in nodes_by_id.items():
            node.mark_relationships_as_fetched(names={schema.name})
            missing_peer_id = next((peer_id for peer_id in peer_ids[node_id] if peer_id not in peers), None)
            if missing_peer_id:
                errors[node_id] = NodeNotFoundError(
                    branch_name=node.get_branch().name, node_type=schema.peer, identifier=missing_peer_id
                )
                continue
            try:
                await node.get_relationship(schema.name).update(
                    db=db, data=[peers[peer_id] for peer_id in peer_ids[node_id]]
                )
            except ValidationError as exc:
                errors[node_id] = exc
        return errors
