from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from infrahub.core.constants import NODE_METADATA_PREFIX, RelationshipCardinality
from infrahub.core.ownership.input import OWNERS_KEY, RELATIONSHIP_LISTS_KEY, SOURCES_KEY
from infrahub.exceptions import ValidationError

if TYPE_CHECKING:
    from graphene.types.inputobjecttype import InputObjectTypeContainer

    from infrahub.core.schema import MainSchemaTypes

PEER_KEY = "peer"
PEERS_KEY = "peers"
LINK_OWNER_KEY = "_relation__owner"
LINK_OWNER_REFUSAL = (
    "Links have no owners. Use `owners` on the relationship input to set the owners of the relationship"
)


def read_relationship_inputs(data: InputObjectTypeContainer, schema: MainSchemaTypes) -> InputObjectTypeContainer:
    """Return the input with the peers of each relationship in place of its object.

    A relationship input that leaves out its peers changes no peer, so its name leaves the input. The owners and the
    sources of the relationships go to `node_metadata`, under the key that the owner input parser reads.

    Raises:
        ValidationError: When a relationship input is null, when `peers` is null, or when a peer gives a link owner.

    """
    converted: dict[str, Any] = dict(data)
    lists: dict[str, dict[str, Any]] = {}
    for relationship in schema.relationships:
        name = relationship.name
        if name not in converted:
            continue
        value = converted.pop(name)
        if value is None:
            raise ValidationError(
                {name: "A relationship input cannot be null. To remove peers, use `peer: null` or `peers: []`"}
            )
        key = PEERS_KEY if relationship.cardinality == RelationshipCardinality.MANY else PEER_KEY
        if key in value:
            peers = value[key]
            if key == PEERS_KEY and peers is None:
                raise ValidationError(
                    {f"{name}.{PEERS_KEY}": "`peers` cannot be null. To remove all peers, use `peers: []`"}
                )
            _refuse_link_owners(peers=peers if key == PEERS_KEY else [peers], path=f"{name}.{key}")
            converted[name] = peers
        if given := {list_key: value[list_key] for list_key in (OWNERS_KEY, SOURCES_KEY) if list_key in value}:
            lists[name] = given
    if lists:
        node_metadata = converted.get(NODE_METADATA_PREFIX) or {}
        converted[NODE_METADATA_PREFIX] = {**node_metadata, RELATIONSHIP_LISTS_KEY: lists}
    return type(data)(converted)


def _refuse_link_owners(peers: list[Any], path: str) -> None:
    for peer in peers:
        if isinstance(peer, Mapping) and peer.get(LINK_OWNER_KEY) is not None:
            raise ValidationError({path: LINK_OWNER_REFUSAL})
