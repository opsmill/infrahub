from __future__ import annotations

from graphene import Boolean, Enum, Field, InputObjectType, List, NonNull, ObjectType, String

from infrahub.core.ownership.models import OwnerOrigin, OwnerState
from infrahub.graphql.constants import FIELD_OWNERS_DEPRECATION_REASON
from infrahub.graphql.resolvers.ownership import field_permissions_resolver, metadata_node_resolver
from infrahub.graphql.types.enums import BranchRelativePermissionDecision

OwnerStateEnum = Enum.from_enum(OwnerState, name="OwnerState")
OwnerOriginEnum = Enum.from_enum(OwnerOrigin, name="OwnerOrigin")


class InfrahubMetadataNode(ObjectType):
    """A node that metadata refers to: an owner, a source, or the origin of owners."""

    id = String(required=True)
    kind = String(required=False, resolver=metadata_node_resolver)
    display_label = String(required=False, resolver=metadata_node_resolver)
    hfid = List(NonNull(String), required=False, resolver=metadata_node_resolver)
    is_deleted = Boolean(required=True, resolver=metadata_node_resolver)


class InfrahubOwnership(ObjectType):
    """Owner state of a node or a field, and the owners that apply to it."""

    state = Field(
        OwnerStateEnum,
        required=True,
        description="What a user set on the item itself. A copy from an object template is INHERIT",
    )
    origin = Field(
        OwnerOriginEnum, required=False, description="Where the owners that apply come from. Null when nothing applies"
    )
    origin_node = Field(
        InfrahubMetadataNode, required=False, description="The profile, template, parent or node that holds the owners"
    )
    owners = List(
        NonNull(InfrahubMetadataNode),
        required=True,
        description="Owners that apply, own or inherited. A deleted owner has is_deleted: true",
    )


class InfrahubFieldOwnership(ObjectType):
    field = String(required=True)
    ownership = Field(InfrahubOwnership, required=True)


class InfrahubFieldSources(ObjectType):
    field = String(required=True)
    sources = List(NonNull(InfrahubMetadataNode), required=True)


class InfrahubFieldPermission(ObjectType):
    field = String(required=True)
    update = Field(BranchRelativePermissionDecision, required=True)


class InfrahubNodePermissions(ObjectType):
    """What the user of the request can do to a node and to its attributes and relationships."""

    update = Field(BranchRelativePermissionDecision, required=True)
    delete = Field(BranchRelativePermissionDecision, required=True)
    hand_over = Field(BranchRelativePermissionDecision, required=True, description="The action for changing owners")
    fields = Field(
        List(NonNull(InfrahubFieldPermission)),
        required=True,
        fields=List(NonNull(String)),
        resolver=field_permissions_resolver,
        description=(
            "Without `fields`, all attributes and relationships of the node. "
            "A name in `fields` that the node does not have gives no entry"
        ),
    )


OWNERS_INPUT_DESCRIPTION = "Left out: no change. null: inherit. []: no owner. List: own owners"
SOURCES_INPUT_DESCRIPTION = "Left out: no change. []: no source. List: own sources. null is refused"
TARGET_SOURCES_INPUT_DESCRIPTION = "Left out: no change. null or []: gives no source. List: the given sources"


class MetadataNodeInput(InputObjectType):
    """An owner or a source. Give `id`, or `hfid` with `kind`."""

    id = String(required=False)
    hfid = List(NonNull(String), required=False)
    kind = String(required=False)


class FieldOwnersInput(InputObjectType):
    field = String(required=True, description="Name of an attribute or a relationship")
    owners = List(NonNull(MetadataNodeInput), description=OWNERS_INPUT_DESCRIPTION)


class FieldSourcesInput(InputObjectType):
    field = String(
        required=True, description="Name of an attribute or a relationship that the profile or the object template sets"
    )
    sources = List(NonNull(MetadataNodeInput), description=TARGET_SOURCES_INPUT_DESCRIPTION)


class NodeMetadataInput(InputObjectType):
    owners = List(NonNull(MetadataNodeInput), description=OWNERS_INPUT_DESCRIPTION)
    field_owners = List(
        NonNull(FieldOwnersInput),
        description="The owners of attributes and relationships, by name",
        deprecation_reason=FIELD_OWNERS_DEPRECATION_REASON,
    )
    target_owners = List(
        NonNull(MetadataNodeInput),
        description="Profiles and object templates only: the owners given to their nodes. null: gives nothing",
    )
    target_field_owners = List(
        NonNull(FieldOwnersInput),
        description="Profiles and object templates only: the owners given to one field of their nodes",
    )
    target_sources = List(
        NonNull(MetadataNodeInput),
        description="Profiles and object templates only: the sources given to their nodes. null or []: gives no source",
    )
    target_field_sources = List(
        NonNull(FieldSourcesInput),
        description="Profiles and object templates only: the sources given to one attribute or relationship of their nodes",
    )
    sources = List(NonNull(MetadataNodeInput), description="Left out: no change. null or []: no sources")
