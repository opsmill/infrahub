from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from infrahub.core.constants import (
    PROFILES_RELATIONSHIP_NAME,
    BranchSupportType,
    MetadataOptions,
    RelationshipDirection,
)
from infrahub.core.constants.schema import HFID_ATTRIBUTE_NAME
from infrahub.core.manager import NodeManager
from infrahub.core.query.node import NodeListGetRelationshipsQuery
from infrahub.core.relationship.model import PREFIX_PROPERTY
from infrahub.exceptions import ValidationError

if TYPE_CHECKING:
    from collections.abc import Mapping

    from infrahub.core.branch import Branch
    from infrahub.core.node import Node
    from infrahub.core.query.node import GroupedPeerNodes
    from infrahub.core.schema import RelationshipSchema
    from infrahub.database import InfrahubDatabase

NODE_IDENTIFIER_KEYS = frozenset({"id", "hfid"})
PEER_IDENTIFIER_KEYS = frozenset({"id", "hfid", "kind"})
PEER_POOL_KEY = "from_pool"
PEER_PROPERTY_OPTIONS = {
    f"{PREFIX_PROPERTY}is_protected": MetadataOptions.IS_PROTECTED,
    f"{PREFIX_PROPERTY}owner": MetadataOptions.OWNER,
    f"{PREFIX_PROPERTY}source": MetadataOptions.SOURCE,
}
NEW_PEER_PROPERTIES: dict[MetadataOptions, Any] = {
    MetadataOptions.IS_PROTECTED: False,
    MetadataOptions.OWNER: None,
    MetadataOptions.SOURCE: None,
}


@dataclass(frozen=True)
class RequestedPeer:
    """A peer as the payload names it, by its id or else by its HFID."""

    peer_id: str | None
    hfid: list[str] | None
    kind: str | None
    properties: dict[MetadataOptions, Any]


@dataclass(frozen=True)
class StoredPeer:
    """A peer as the database holds it."""

    kind: str
    properties: dict[MetadataOptions, Any]


@dataclass(frozen=True)
class RelationshipComparison:
    """The peers of one relationship that are left to match: named by their HFID on one side, stored on the other."""

    schema: RelationshipSchema
    requested: list[RequestedPeer]
    stored: dict[str, StoredPeer]


class NodePayloadComparator:
    """Tell whether an update of a stored node with a payload would write nothing.

    The answer is False when only the update itself can tell, for example for a value drawn from a resource pool
    or for a node that has a profile, so a caller can skip the update whenever the answer is True.
    """

    def __init__(self, db: InfrahubDatabase, branch: Branch) -> None:
        self.db = db
        self.branch = branch

    async def is_unchanged(self, node: Node, payload: Mapping[str, Any]) -> bool:
        """Compare the payload with the node, which must hold what was just read from the database."""
        if node.uses_profiles():
            return False

        schema = node.get_schema()
        attribute_names, relationship_names = set(schema.attribute_names), set(schema.relationship_names)
        requested_peers: dict[str, list[RequestedPeer]] = {}
        for name, value in payload.items():
            if name in NODE_IDENTIFIER_KEYS:
                continue
            if name in attribute_names:
                if not await self._attribute_is_unchanged(node=node, name=name, value=value):
                    return False
            elif name in relationship_names:
                peers = self._parse_peers(schema=schema.get_relationship(name=name), value=value)
                if peers is None:
                    return False
                requested_peers[name] = peers
            else:
                return False

        # A profile can change the node on any update, so a node that has one is never compared.
        if PROFILES_RELATIONSHIP_NAME in relationship_names:
            requested_peers.setdefault(PROFILES_RELATIONSHIP_NAME, [])
        if requested_peers.get(PROFILES_RELATIONSHIP_NAME):
            return False

        return await self._relationships_are_unchanged(node=node, requested_peers=requested_peers)

    async def _attribute_is_unchanged(self, node: Node, name: str, value: dict[str, Any] | None) -> bool:
        try:
            return await node.get_attribute(name=name).is_unchanged_by(data=value)
        except ValidationError:
            # The update refuses the payload too, and reports its errors in its own order.
            return False

    def _parse_peers(self, schema: RelationshipSchema, value: Any) -> list[RequestedPeer] | None:
        """Return the peers the payload gives the relationship, or None when they cannot be compared."""
        if schema.branch is BranchSupportType.AGNOSTIC and not self.branch.is_default:
            # The update compares the peers of such a relationship with the ones of every branch.
            return None

        if value is None:
            items = []
        else:
            items = value if isinstance(value, list) else [value]

        min_count = 0 if schema.optional else schema.min_count
        if len(items) < min_count or (schema.max_count and len(items) > schema.max_count):
            return None
        if not items and schema.hierarchical:
            # A kind at the top or at the bottom of its hierarchy refuses even an empty value.
            return None

        peers: list[RequestedPeer] = []
        for item in items:
            peer = self._parse_peer(item=item)
            if peer is None:
                return None
            peers.append(peer)
        return peers

    def _parse_peer(self, item: Any) -> RequestedPeer | None:
        if not isinstance(item, dict):
            return None
        if item.get(PEER_POOL_KEY) is not None:
            return None
        # GraphQL fills in null for a pool that the request leaves out.
        properties = {key: value for key, value in item.items() if key not in PEER_IDENTIFIER_KEYS | {PEER_POOL_KEY}}
        if not properties.keys() <= PEER_PROPERTY_OPTIONS.keys():
            return None
        peer_id, hfid = item.get("id"), item.get("hfid")
        if not peer_id and not hfid:
            return None
        return RequestedPeer(
            peer_id=str(peer_id) if peer_id else None,
            hfid=list(hfid) if hfid else None,
            kind=item.get("kind"),
            properties={PEER_PROPERTY_OPTIONS[key]: value for key, value in properties.items()},
        )

    async def _relationships_are_unchanged(self, node: Node, requested_peers: dict[str, list[RequestedPeer]]) -> bool:
        if not requested_peers:
            return True

        schemas = [node.get_schema().get_relationship(name=name) for name in requested_peers]
        grouped_peers = await self._read_stored_peers(node=node, schemas=schemas)

        comparisons: list[RelationshipComparison] = []
        for schema in schemas:
            stored = self._get_stored_peers(node=node, schema=schema, grouped_peers=grouped_peers)
            requested = requested_peers[schema.name]
            if len(requested) != len(stored):
                return False
            if any(peer.properties[MetadataOptions.SOURCE] is not None for peer in stored.values()):
                # The source can be a profile, which an update that names the peer removes.
                return False

            for peer in requested:
                if peer.peer_id is None:
                    continue
                # Each stored peer matches once, so a peer that the payload repeats finds none left.
                stored_peer = stored.pop(peer.peer_id, None)
                if stored_peer is None or stored_peer.properties != stored_peer.properties | peer.properties:
                    return False
            if stored:
                with_hfid = [peer for peer in requested if peer.peer_id is None]
                comparisons.append(RelationshipComparison(schema=schema, requested=with_hfid, stored=stored))

        return not comparisons or await self._peers_match_their_hfid(comparisons=comparisons)

    async def _read_stored_peers(self, node: Node, schemas: list[RelationshipSchema]) -> GroupedPeerNodes:
        identifiers: dict[RelationshipDirection, list[str]] = {direction: [] for direction in RelationshipDirection}
        for schema in schemas:
            identifiers[schema.direction].append(schema.get_identifier())
        query = await NodeListGetRelationshipsQuery.init(
            db=self.db,
            ids=[node.get_id()],
            outbound_identifiers=identifiers[RelationshipDirection.OUTBOUND],
            inbound_identifiers=identifiers[RelationshipDirection.INBOUND],
            bidirectional_identifiers=identifiers[RelationshipDirection.BIDIR],
            branch=self.branch,
            include_metadata=MetadataOptions.IS_PROTECTED | MetadataOptions.LINKED_NODES,
        )
        await query.execute(db=self.db)
        return query.get_peers_group_by_node()

    def _get_stored_peers(
        self, node: Node, schema: RelationshipSchema, grouped_peers: GroupedPeerNodes
    ) -> dict[str, StoredPeer]:
        node_id, identifier, direction = node.get_id(), schema.get_identifier(), schema.direction
        stored: dict[str, StoredPeer] = {}
        for peer_id in grouped_peers.get_peer_ids(node_id=node_id, rel_name=identifier, direction=direction):
            metadata = grouped_peers.get_metadata_map(
                node_id=node_id, rel_name=identifier, direction=direction, peer_id=peer_id
            )
            stored[peer_id] = StoredPeer(
                kind=grouped_peers.get_peer_kind(peer_id=peer_id),
                properties={option: metadata.get(option) for option in PEER_PROPERTY_OPTIONS.values()},
            )
        return stored

    async def _peers_match_their_hfid(self, comparisons: list[RelationshipComparison]) -> bool:
        labels = await NodeManager.get_stored_labels(
            db=self.db,
            ids=[peer_id for comparison in comparisons for peer_id in comparison.stored],
            branch=self.branch,
            label_names=[HFID_ATTRIBUTE_NAME],
        )
        for comparison in comparisons:
            schema = comparison.schema
            peer_schema = self.db.schema.get(name=schema.peer, branch=self.branch, duplicate=False)
            stored_by_hfid = {
                (peer.kind, tuple(labels[peer_id].hfid or [])): peer
                for peer_id, peer in comparison.stored.items()
                if peer_id in labels
            }
            for requested in comparison.requested:
                # The kind only counts when the schema leaves it open.
                kind = requested.kind if peer_schema.is_generic_schema and requested.kind else schema.peer
                stored_peer = stored_by_hfid.pop((kind, tuple(requested.hfid or [])), None)
                # An update resets the properties that the payload leaves out for a peer named by its HFID.
                if stored_peer is None or stored_peer.properties != NEW_PEER_PROPERTIES | requested.properties:
                    return False
        return True
