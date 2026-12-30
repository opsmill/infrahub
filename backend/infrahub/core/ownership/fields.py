"""Reserved field names, values and labels that the changelog and the diff use for the owner lists of a node."""

from __future__ import annotations

from typing import TYPE_CHECKING

import ujson

from infrahub.core.constants.database import DatabaseEdgeType
from infrahub.core.constants.schema import NodeProperty

from .models import (
    NODE_HOLDER,
    NODE_SOURCES_HOLDER,
    NODE_TARGET_HOLDER,
    NODE_TARGET_SOURCES_HOLDER,
    HolderKey,
    HolderList,
    HolderVertex,
)

if TYPE_CHECKING:
    from infrahub.core.schema import MainSchemaTypes
    from infrahub.core.schema.schema_branch import SchemaBranch

NODE_OWNERS_FIELD = "node_metadata__owners"
NODE_TARGET_OWNERS_FIELD = "node_metadata__target_owners"
NODE_SOURCES_FIELD = "node_metadata__sources"
NODE_TARGET_SOURCES_FIELD = "node_metadata__target_sources"
NODE_FIELDS = {
    NODE_HOLDER: NODE_OWNERS_FIELD,
    NODE_TARGET_HOLDER: NODE_TARGET_OWNERS_FIELD,
    NODE_SOURCES_HOLDER: NODE_SOURCES_FIELD,
    NODE_TARGET_SOURCES_HOLDER: NODE_TARGET_SOURCES_FIELD,
}
"""The reserved field name of each holder that has no field of the node."""

FIELD_OWNERS_SUFFIX = "__owners"
FIELD_TARGET_OWNERS_SUFFIX = "__target_owners"
FIELD_SOURCES_SUFFIX = "__sources"
FIELD_TARGET_SOURCES_SUFFIX = "__target_sources"
ATTRIBUTE_OWNERS_PROPERTY = "owners"
"""The property that a changelog records the owner list of an attribute under."""

ATTRIBUTE_SOURCES_PROPERTY = "sources"
"""The property that a changelog records the source list of an attribute under."""

ATTRIBUTE_OWNER_PROPERTIES = frozenset(
    {NodeProperty.OWNER.value, NodeProperty.SOURCE.value, ATTRIBUTE_OWNERS_PROPERTY, ATTRIBUTE_SOURCES_PROPERTY}
)
"""The properties that a changelog records the owners and the sources of an attribute under."""

OWNERS_CHANGELOG_KIND = "List"
"""The attribute kind that a changelog gives to the owner list of a holder."""

DELETED_OWNER_LABEL = "deleted owner"
DELETED_SOURCE_LABEL = "deleted source"
OWNER_LABEL_SEPARATOR = ", "


def holder_field_name(holder: HolderKey, field: str | None = None) -> str:
    """Return the field name that the diff shows the owners of a holder under.

    Args:
        holder: The holder of the owners.
        field: The name of the relationship or of the attribute, for a holder of the owners of one field.

    Raises:
        ValueError: When the diff has no field name for the holder.

    """
    if holder in NODE_FIELDS:
        return NODE_FIELDS[holder]
    if holder.is_attribute:
        return str(holder.attribute)
    if field and holder.vertex == HolderVertex.TARGET_SET:
        suffix = FIELD_TARGET_SOURCES_SUFFIX if holder.holds == HolderList.SOURCES else FIELD_TARGET_OWNERS_SUFFIX
        return f"{field}{suffix}"
    if field and holder.vertex == HolderVertex.FIELD_SET:
        return f"{field}{FIELD_SOURCES_SUFFIX if holder.holds == HolderList.SOURCES else FIELD_OWNERS_SUFFIX}"
    raise ValueError(f"The diff has no field name for the {holder.holds.value} of a {holder.vertex.value} holder")


def stored_holder_field_name(holder: HolderKey, schema: MainSchemaTypes, schema_branch: SchemaBranch) -> str | None:
    """Return the field name that the diff shows the owners of a holder of a node under.

    Args:
        holder: The holder of the owners.
        schema: The schema of the node.
        schema_branch: The schema of the branch of the node.

    Returns:
        None for the owners and the sources of an attribute, which have no reserved name, and when the kind has no
        attribute or relationship for the holder.

    """
    if holder in NODE_FIELDS:
        return NODE_FIELDS[holder]
    if holder.is_attribute:
        return None
    if holder.vertex == HolderVertex.TARGET_SET:
        # A profile or an object template gives owners to the fields of the kind that it is for.
        schema = schema_branch.get(name=schema.name, duplicate=False)
    field = holder.field_name(schema=schema)
    return holder_field_name(holder=holder, field=field) if field else None


def diff_field_name(holder: HolderKey, kind: str, schema_branches: list[SchemaBranch]) -> str | None:
    """Return the field name that the diff shows the owners of a holder under, from the first schema with the kind.

    Returns:
        None when no schema has the kind of a set holder, or when the kind has no field for the holder.

    """
    if holder.is_attribute:
        return holder.attribute
    if holder in NODE_FIELDS:
        return NODE_FIELDS[holder]
    schema_branch = next((schema for schema in schema_branches if schema.has(name=kind)), None)
    if schema_branch is None:
        return None
    return stored_holder_field_name(
        holder=holder, schema=schema_branch.get(name=kind, duplicate=False), schema_branch=schema_branch
    )


def owner_list_value(owner_ids: tuple[str, ...] | None) -> str | None:
    """Return the diff value of an owner state: None for inherit, else a JSON list of the sorted owner IDs."""
    if owner_ids is None:
        return None
    return ujson.dumps(sorted(owner_ids))


def attribute_owners_change(
    owner_ids: tuple[str, ...] | None, previous_owner_ids: tuple[str, ...] | None, is_source: bool = False
) -> tuple[str, str | None, str | None]:
    """Return the property, the value and the previous value that a changelog records for the owners of an attribute.

    A change between one owner and none gives the `owner` property with the owner IDs, as the save of the `owner`
    property does. Any other change gives the `owners` property with the owner lists. With `is_source`, the same
    rule gives the `source` or the `sources` property.
    """
    if all(ids is None or len(ids) == 1 for ids in (owner_ids, previous_owner_ids)):
        return (
            NodeProperty.SOURCE.value if is_source else NodeProperty.OWNER.value,
            owner_ids[0] if owner_ids else None,
            previous_owner_ids[0] if previous_owner_ids else None,
        )
    return (
        ATTRIBUTE_SOURCES_PROPERTY if is_source else ATTRIBUTE_OWNERS_PROPERTY,
        owner_list_value(owner_ids=owner_ids),
        owner_list_value(previous_owner_ids),
    )


def holder_from_field_name(field_name: str) -> HolderKey | None:
    """Return the holder that the diff shows under a reserved field name, and None for any other field name."""
    return next((holder for holder, name in NODE_FIELDS.items() if name == field_name), None)


def field_owners_holder(field_name: str, schema: MainSchemaTypes, schema_branch: SchemaBranch) -> HolderKey | None:
    """Return the holder that the diff shows under the reserved name of the owners of one field of a node.

    Args:
        field_name: A field name of the diff.
        schema: The schema of the node.
        schema_branch: The schema of the branch of the node.

    Returns:
        None when the name is not the reserved name of a field of the kind.

    """
    for target_suffix in (FIELD_TARGET_OWNERS_SUFFIX, FIELD_TARGET_SOURCES_SUFFIX):
        if field_name.endswith(target_suffix):
            # A profile or an object template gives owners and sources to the fields of the kind that it is for.
            holder = HolderKey.for_field(
                schema=schema_branch.get(name=schema.name, duplicate=False),
                field_name=field_name.removesuffix(target_suffix),
                given=True,
            )
            return holder.sources() if holder and target_suffix == FIELD_TARGET_SOURCES_SUFFIX else holder
    for suffix in (FIELD_OWNERS_SUFFIX, FIELD_SOURCES_SUFFIX):
        if field_name.endswith(suffix):
            holder = HolderKey.for_field(schema=schema, field_name=field_name.removesuffix(suffix))
            # The diff shows the owners and the sources of an attribute under the name of the attribute.
            if holder is None or holder.vertex != HolderVertex.FIELD_SET:
                return None
            return holder if suffix == FIELD_OWNERS_SUFFIX else holder.sources()
    return None


def is_owners_field_name(field_name: str) -> bool:
    """Tell if an attribute name of the diff is a reserved name for the owner list or the source list of a holder."""
    return field_name == NODE_SOURCES_FIELD or field_name.endswith(
        (FIELD_OWNERS_SUFFIX, FIELD_TARGET_OWNERS_SUFFIX, FIELD_SOURCES_SUFFIX, FIELD_TARGET_SOURCES_SUFFIX)
    )


def is_list_property(property_type: DatabaseEdgeType) -> bool:
    """Tell if a property of an attribute in the diff is the owner list or the source list of a holder."""
    return property_type in {DatabaseEdgeType.HAS_OWNER, DatabaseEdgeType.HAS_SOURCE}


def deleted_label(is_source: bool) -> str:
    """Return the label that a list shows in place of a deleted node."""
    return DELETED_SOURCE_LABEL if is_source else DELETED_OWNER_LABEL


def is_owner_list_path(path: str) -> bool:
    """Tell if the path identifier of a property of a node field in the diff is an owner list or a source list."""
    return path.endswith(
        (f"/property/{DatabaseEdgeType.HAS_OWNER.value}", f"/property/{DatabaseEdgeType.HAS_SOURCE.value}")
    )


def owner_ids_from_value(value: str | None) -> list[str] | None:
    """Return the owner IDs of a diff value, and None when the value is not a list of owners."""
    if value is None or not value.startswith("["):
        return None
    return list(ujson.loads(value))


def stored_owner_ids(value: str | None) -> tuple[str, ...] | None:
    """Return the owner IDs of the diff value of an owner list, and None when the value is None."""
    if value is None:
        return None
    owner_ids = owner_ids_from_value(value=value)
    # A diff that a release with one owner for each attribute stored holds the owner ID alone.
    return (value,) if owner_ids is None else tuple(owner_ids)
