from __future__ import annotations

from graphene import InputField, InputObjectType, List, NonNull

from .attribute import NumberPoolRangeInput, RelatedIPAddressNodeInput, RelatedIPPrefixNodeInput, RelatedNodeInput
from .ownership import OWNERS_INPUT_DESCRIPTION, SOURCES_INPUT_DESCRIPTION, MetadataNodeInput

PEER_INPUT_DESCRIPTION = "Left out: no change. null: removes the peer"
PEERS_INPUT_DESCRIPTION = "Left out: no change. []: removes all peers. null is refused"
RELATIONSHIP_OWNERS_INPUT_DESCRIPTION = (
    f"The owners of the relationship, also without peers. {OWNERS_INPUT_DESCRIPTION}"
)
RELATIONSHIP_SOURCES_INPUT_DESCRIPTION = (
    f"The sources of the relationship, also without peers. {SOURCES_INPUT_DESCRIPTION}"
)


class RelationshipListsInput(InputObjectType):
    class Meta:
        abstract = True

    owners = List(NonNull(MetadataNodeInput), description=RELATIONSHIP_OWNERS_INPUT_DESCRIPTION)
    sources = List(NonNull(MetadataNodeInput), description=RELATIONSHIP_SOURCES_INPUT_DESCRIPTION)


class RelationshipOneInput(RelationshipListsInput):
    """A relationship of cardinality one: its peer, its owners and its sources. A null input is refused."""

    peer = InputField(RelatedNodeInput, description=PEER_INPUT_DESCRIPTION)


class RelationshipManyInput(RelationshipListsInput):
    """A relationship of cardinality many: its peers, its owners and its sources. A null input is refused."""

    peers = List(RelatedNodeInput, description=PEERS_INPUT_DESCRIPTION)


class IPPrefixRelationshipOneInput(RelationshipListsInput):
    """A relationship of cardinality one to an IP prefix: its peer, its owners and its sources."""

    peer = InputField(RelatedIPPrefixNodeInput, description=PEER_INPUT_DESCRIPTION)


class IPPrefixRelationshipManyInput(RelationshipListsInput):
    """A relationship of cardinality many to IP prefixes: its peers, its owners and its sources."""

    peers = List(RelatedIPPrefixNodeInput, description=PEERS_INPUT_DESCRIPTION)


class IPAddressRelationshipOneInput(RelationshipListsInput):
    """A relationship of cardinality one to an IP address: its peer, its owners and its sources."""

    peer = InputField(RelatedIPAddressNodeInput, description=PEER_INPUT_DESCRIPTION)


class IPAddressRelationshipManyInput(RelationshipListsInput):
    """A relationship of cardinality many to IP addresses: its peers, its owners and its sources."""

    peers = List(RelatedIPAddressNodeInput, description=PEERS_INPUT_DESCRIPTION)


class NumberPoolRangesInput(RelationshipListsInput):
    """The ranges of a number pool, with the owners and the sources of the relationship."""

    # A null range declares nothing, so the list refuses it rather than reading it as a smaller range set.
    peers = List(NonNull(NumberPoolRangeInput), description=PEERS_INPUT_DESCRIPTION)
