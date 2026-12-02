from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import TYPE_CHECKING

from infrahub.core.constants import SchemaPathType
from infrahub.core.constants.schema import (
    DEFAULT_FILTER_PROPERTY,
    DISPLAY_LABELS_PROPERTY,
    HUMAN_FRIENDLY_ID_PROPERTY,
    INHERIT_FROM_PROPERTY,
    ORDER_BY_PROPERTY,
    UNIQUE_PROPERTY,
    UNIQUENESS_CONSTRAINTS_PROPERTY,
)
from infrahub.core.schema.basenode_schema import schema_path_field_name
from infrahub.exceptions import SchemaDerivationError

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from pydantic import JsonValue

    from infrahub.core.schema.basenode_schema import SchemaPathRewrite, UniquenessConstraintsChange


@dataclass(frozen=True)
class SchemaValueRef:
    """The address of one value of a schema, with the names that the schema holds after a load.

    A removed attribute or relationship has no name after the load, so a reference names it by its name before the
    load.

    Raises:
        SchemaDerivationError: When the fields do not form a kind, an element, a property of either, or an entry
            of `uniqueness_constraints` or `inherit_from` of a kind.

    """

    kind: str
    path_type: SchemaPathType
    element_name: str | None = None
    property_name: str | None = None
    """Dotted when nested, such as `parameters.regex`."""

    entry: str | None = None
    """One entry of `uniqueness_constraints` or `inherit_from`; not set when the reference names the whole list."""

    def __post_init__(self) -> None:
        if self.path_type == SchemaPathType.NODE and self.element_name is not None:
            raise SchemaDerivationError(rule=f"A reference to the kind {self.kind!r} names no element")
        if self.path_type != SchemaPathType.NODE and self.element_name is None:
            raise SchemaDerivationError(rule=f"A reference of the type {self.path_type.value!r} names an element")
        if self.entry is not None and (
            self.path_type != SchemaPathType.NODE or self.property_name not in _ENTRY_OF_ITEM_BY_PROPERTY
        ):
            raise SchemaDerivationError(
                rule=f"Only a reference to {' or '.join(sorted(_ENTRY_OF_ITEM_BY_PROPERTY))} of a kind names an entry"
            )


@dataclass(frozen=True)
class SchemaDerivation:
    """A value that a step of schema processing wrote, and the values that it read to calculate it.

    Raises:
        SchemaDerivationError: When no source is given.

    """

    derived: SchemaValueRef
    sources: tuple[SchemaValueRef, ...]

    def __post_init__(self) -> None:
        if not self.sources:
            raise SchemaDerivationError(rule="A derivation names at least one source")


def uniqueness_constraint_entry(paths: Iterable[str]) -> str:
    """Return the entry text of one uniqueness constraint, the same for its paths in any order."""
    return ",".join(sorted(paths))


def inherit_from_entry(generic_kind: str) -> str:
    """Return the entry text of one generic in the list of generics that a kind inherits from."""
    return generic_kind


def _uniqueness_constraint_item_entry(item: JsonValue) -> str | None:
    if not isinstance(item, list):
        return None
    paths = [path for path in item if isinstance(path, str)]
    return uniqueness_constraint_entry(paths=paths) if len(paths) == len(item) else None


def _inherit_from_item_entry(item: JsonValue) -> str | None:
    return inherit_from_entry(generic_kind=item) if isinstance(item, str) else None


_ENTRY_OF_ITEM_BY_PROPERTY: dict[str, Callable[[JsonValue], str | None]] = {
    UNIQUENESS_CONSTRAINTS_PROPERTY: _uniqueness_constraint_item_entry,
    INHERIT_FROM_PROPERTY: _inherit_from_item_entry,
}
"""The properties of a kind that have entries, with the entry text of an item of their list, or `None` for an item
that is not one."""


def property_entries(*, property_name: str | None, value: JsonValue) -> set[str] | None:
    """Return the entry texts of a value of `uniqueness_constraints` or `inherit_from`.

    Returns `None` when the value is not a list of entries of one of these two properties.
    """
    entry_of_item = _ENTRY_OF_ITEM_BY_PROPERTY.get(property_name) if property_name is not None else None
    if entry_of_item is None or not isinstance(value, list):
        return None
    entries: set[str] = set()
    for item in value:
        entry = entry_of_item(item)
        if entry is None:
            return None
        entries.add(entry)
    return entries


def node_property_value(*, kind: str, property_name: str) -> SchemaValueRef:
    """Return the reference to one property of a kind."""
    return SchemaValueRef(kind=kind, path_type=SchemaPathType.NODE, property_name=property_name)


def human_friendly_id_value(*, kind: str) -> SchemaValueRef:
    """Return the reference to the human-friendly ID of a kind."""
    return node_property_value(kind=kind, property_name=HUMAN_FRIENDLY_ID_PROPERTY)


def inherit_from_value(*, kind: str, generic_kind: str) -> SchemaValueRef:
    """Return the reference to one generic in the list of generics that a kind inherits from."""
    return SchemaValueRef(
        kind=kind,
        path_type=SchemaPathType.NODE,
        property_name=INHERIT_FROM_PROPERTY,
        entry=inherit_from_entry(generic_kind=generic_kind),
    )


def uniqueness_constraint_value(*, kind: str, paths: Iterable[str]) -> SchemaValueRef:
    """Return the reference to the uniqueness constraint of a kind made of these paths."""
    return SchemaValueRef(
        kind=kind,
        path_type=SchemaPathType.NODE,
        property_name=UNIQUENESS_CONSTRAINTS_PROPERTY,
        entry=uniqueness_constraint_entry(paths=paths),
    )


def attribute_value(*, kind: str, attribute_name: str, property_name: str | None = None) -> SchemaValueRef:
    """Return the reference to an attribute, or to one property of it."""
    return SchemaValueRef(
        kind=kind, path_type=SchemaPathType.ATTRIBUTE, element_name=attribute_name, property_name=property_name
    )


def attribute_unique_value(*, kind: str, attribute_name: str) -> SchemaValueRef:
    """Return the reference to `unique` of an attribute."""
    return attribute_value(kind=kind, attribute_name=attribute_name, property_name=UNIQUE_PROPERTY)


def relationship_value(*, kind: str, relationship_name: str, property_name: str | None = None) -> SchemaValueRef:
    """Return the reference to a relationship, or to one property of it."""
    return SchemaValueRef(
        kind=kind, path_type=SchemaPathType.RELATIONSHIP, element_name=relationship_name, property_name=property_name
    )


def element_property_derivation(
    *,
    kind: str,
    path_type: SchemaPathType,
    element_name: str,
    derived_property: str,
    source_properties: tuple[str, ...],
) -> SchemaDerivation:
    """Return the record of a property of an attribute or a relationship calculated from other properties of it."""
    return SchemaDerivation(
        derived=SchemaValueRef(
            kind=kind, path_type=path_type, element_name=element_name, property_name=derived_property
        ),
        sources=tuple(
            SchemaValueRef(kind=kind, path_type=path_type, element_name=element_name, property_name=source_property)
            for source_property in source_properties
        ),
    )


def path_property_derivations(
    *, rewrite: SchemaPathRewrite, sources: Callable[[list[str]], tuple[SchemaValueRef, ...]]
) -> list[SchemaDerivation]:
    """Return the records of the path properties that a rewrite of attribute and relationship names changed, in the order of the properties.

    A record takes the sources that `sources` gives for the paths of its property before the rewrite. The uniqueness
    constraints give one record for each constraint that is in only one of the lists before and after, whose sources are
    those of the paths of the constraint itself when it is only in the list before, and of the constraints before that
    the rewrite turned into it when it is only in the list after. A change that keeps the same constraints, such as a
    removed duplicate, gives one record for the whole list, with the sources of every path before.
    """
    derivations: list[SchemaDerivation] = []
    if rewrite.uniqueness_constraints is not None:
        derivations.extend(
            _uniqueness_constraints_derivations(
                kind=rewrite.kind, change=rewrite.uniqueness_constraints, sources=sources
            )
        )
    for property_name, change in (
        (HUMAN_FRIENDLY_ID_PROPERTY, rewrite.human_friendly_id),
        (DISPLAY_LABELS_PROPERTY, rewrite.display_labels),
        (ORDER_BY_PROPERTY, rewrite.order_by),
    ):
        if change is not None:
            derivations.append(
                SchemaDerivation(
                    derived=node_property_value(kind=rewrite.kind, property_name=property_name),
                    sources=sources(change.before),
                )
            )
    if rewrite.default_filter is not None:
        derivations.append(
            SchemaDerivation(
                derived=node_property_value(kind=rewrite.kind, property_name=DEFAULT_FILTER_PROPERTY),
                sources=sources([rewrite.default_filter.before]),
            )
        )
    return derivations


def changed_fields_named_by(paths: Iterable[str], changed_field_names: Iterable[str]) -> set[str]:
    """Return the changed attribute and relationship names that start one of the paths, or all of them when none does.

    Only the removal of a duplicate uniqueness constraint changes a path property whose paths name no changed attribute
    or relationship, and its record takes every changed one as a source.
    """
    named = {schema_path_field_name(schema_path=path) for path in paths}
    changed = set(changed_field_names)
    return (named & changed) or changed


def _uniqueness_constraints_derivations(
    *,
    kind: str,
    change: UniquenessConstraintsChange,
    sources: Callable[[list[str]], tuple[SchemaValueRef, ...]],
) -> list[SchemaDerivation]:
    entries_before = {uniqueness_constraint_entry(paths=paths) for paths in change.before}
    entries_after = {uniqueness_constraint_entry(paths=constraint.paths) for constraint in change.rewritten}
    if not (changed_entries := sorted(entries_before ^ entries_after)):
        every_path_before = [path for paths in change.before for path in paths]
        return [_uniqueness_constraints_derivation(kind=kind, entry=None, sources=sources(every_path_before))]
    paths_by_entry: defaultdict[str, list[str]] = defaultdict(list)
    for paths in change.before:
        paths_by_entry[uniqueness_constraint_entry(paths=paths)].extend(paths)
    for constraint in change.rewritten:
        for made_from in constraint.made_from:
            paths_by_entry[uniqueness_constraint_entry(paths=constraint.paths)].extend(made_from)
    return [
        _uniqueness_constraints_derivation(kind=kind, entry=entry, sources=sources(paths_by_entry[entry]))
        for entry in changed_entries
    ]


def _uniqueness_constraints_derivation(
    *, kind: str, entry: str | None, sources: tuple[SchemaValueRef, ...]
) -> SchemaDerivation:
    return SchemaDerivation(
        derived=SchemaValueRef(
            kind=kind, path_type=SchemaPathType.NODE, property_name=UNIQUENESS_CONSTRAINTS_PROPERTY, entry=entry
        ),
        sources=sources,
    )
