from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, NamedTuple

from infrahub.core.constants.schema import SCHEMA_ELEMENT_NAME_PROPERTY
from infrahub.core.schema_change.enums import SchemaOperationSection, SchemaOperationType
from infrahub.core.schema_change.operation_names import operation_names_after_load

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.schema_change.operations import SchemaOperation
    from infrahub.core.schema_change.replay.planner import StoredSchemaChange


@dataclass(frozen=True)
class SchemaElementKey:
    """A kind, or an attribute or a relationship of a kind, by the names it has on one side at one moment.

    Raises:
        ValueError: When only one of `section` and `name` is set.

    """

    kind: str
    section: SchemaOperationSection | None
    """`None` for the kind itself."""

    name: str | None
    """`None` for the kind itself."""

    def __post_init__(self) -> None:
        if (self.section is None) != (self.name is None):
            raise ValueError("A schema element key needs both a section and a name, or neither")

    @property
    def description(self) -> str:
        """The key as a phrase of a text that a user reads, such as "the attribute 'serial' of 'InfraDevice'"."""
        match self.section:
            case None:
                return f"the kind '{self.kind}'"
            case SchemaOperationSection.ATTRIBUTES:
                return f"the attribute '{self.name}' of '{self.kind}'"
            case SchemaOperationSection.RELATIONSHIPS:
                return f"the relationship '{self.name}' of '{self.kind}'"


class _Element(NamedTuple):
    kind: str
    """The name that the kind has in the schema that the side started from."""

    section: SchemaOperationSection
    name: str


@dataclass
class _SideNames:
    """What one side renamed, removed and added, after some of its schema changes.

    A kind or an element that is in no field has the name that it has in the schema that the side started from.
    """

    kinds: dict[str, str | None] = field(default_factory=dict)
    """The name now of each kind that the side renamed or removed, by its first name; `None` when removed."""

    added_kinds: set[str] = field(default_factory=set)
    """The name now of each kind that the side added."""

    elements: dict[_Element, str | None] = field(default_factory=dict)
    """The name now of each element that the side renamed or removed, by its first names; `None` when removed."""

    added_elements: set[_Element] = field(default_factory=set)
    """Each element that the side added to a kind that it did not add, by the first name of the kind and its name now."""

    def first_kind(self, kind: str) -> str | None:
        """Return the first name of the kind that has this name now, or `None` when the side added it or has no such kind."""
        if kind in self.added_kinds:
            return None
        for first_name, name_now in self.kinds.items():
            if name_now == kind:
                return first_name
        if kind in self.kinds:
            return None
        return kind

    def first_element_name(self, element: _Element) -> str | None:
        """Return the first name of the element that has this name now, or `None` when the side added it or has no such element."""
        if element in self.added_elements:
            return None
        for first, name_now in self.elements.items():
            if first.kind == element.kind and first.section == element.section and name_now == element.name:
                return first.name
        if element in self.elements:
            return None
        return element.name


class SchemaNameLineage:
    """The names that one side gave, through its schema changes, to the kinds and elements of the schema it started from.

    The names are followed from one schema change to the next, so a name that the side used between two renames is
    not the name of a kind or an element of the lineage.
    """

    def __init__(self, *, schema_change_ids: Sequence[str], names: Sequence[_SideNames]) -> None:
        """Hold the names before each schema change, in order, then the names after the last one.

        Raises:
            ValueError: When `names` does not hold one entry more than `schema_change_ids`.

        """
        if len(names) != len(schema_change_ids) + 1:
            raise ValueError("A name lineage needs the names before each schema change and the names after the last")
        self._schema_change_ids = tuple(schema_change_ids)
        self._names = tuple(names)

    def before(self, *, schema_change_id: str) -> SchemaNameLineage:
        """Return the lineage of the schema changes before this one, whose names its operations use.

        Raises:
            ValueError: When the lineage does not hold the schema change.

        """
        if schema_change_id not in self._schema_change_ids:
            raise ValueError(f"The schema change {schema_change_id!r} is not part of this name lineage")
        index = self._schema_change_ids.index(schema_change_id)
        return SchemaNameLineage(schema_change_ids=self._schema_change_ids[:index], names=self._names[: index + 1])

    def through(self, *, schema_change_id: str) -> SchemaNameLineage:
        """Return the lineage of the schema changes up to this one, this one included.

        Raises:
            ValueError: When the lineage does not hold the schema change.

        """
        if schema_change_id not in self._schema_change_ids:
            raise ValueError(f"The schema change {schema_change_id!r} is not part of this name lineage")
        index = self._schema_change_ids.index(schema_change_id)
        return SchemaNameLineage(schema_change_ids=self._schema_change_ids[: index + 1], names=self._names[: index + 2])

    def current(self, *, origin: SchemaElementKey) -> SchemaElementKey | None:
        """Return the names now of a kind or an element named as the side started, or `None` when the side removed it."""
        names = self._names[-1]
        kind = names.kinds.get(origin.kind, origin.kind)
        if kind is None:
            return None
        if origin.section is None or origin.name is None:
            return SchemaElementKey(kind=kind, section=None, name=None)
        name = names.elements.get(_Element(kind=origin.kind, section=origin.section, name=origin.name), origin.name)
        if name is None:
            return None
        return SchemaElementKey(kind=kind, section=origin.section, name=name)

    def origin(self, *, current: SchemaElementKey) -> SchemaElementKey | None:
        """Return the names that a kind or an element named as now had when the side started, or `None` when the side added it."""
        names = self._names[-1]
        kind = names.first_kind(current.kind)
        if kind is None:
            return None
        if current.section is None or current.name is None:
            return SchemaElementKey(kind=kind, section=None, name=None)
        name = names.first_element_name(_Element(kind=kind, section=current.section, name=current.name))
        if name is None:
            return None
        return SchemaElementKey(kind=kind, section=current.section, name=name)

    def renamed(self) -> dict[SchemaElementKey, SchemaElementKey]:
        """Return the names now of each kind and each element that the side kept under another name, by its first names.

        An element is listed when its own name changed, not when only its kind was renamed.
        """
        names = self._names[-1]
        renamed: dict[SchemaElementKey, SchemaElementKey] = {}
        for first_kind, kind_now in names.kinds.items():
            if kind_now is not None and kind_now != first_kind:
                renamed[SchemaElementKey(kind=first_kind, section=None, name=None)] = SchemaElementKey(
                    kind=kind_now, section=None, name=None
                )
        for first, name_now in names.elements.items():
            kind_now = names.kinds.get(first.kind, first.kind)
            if kind_now is None or name_now is None or name_now == first.name:
                continue
            renamed[SchemaElementKey(kind=first.kind, section=first.section, name=first.name)] = SchemaElementKey(
                kind=kind_now, section=first.section, name=name_now
            )
        return renamed


class SchemaNameLineageBuilder:
    """Builds the name lineage of one side from its applied schema changes."""

    def build(self, *, schema_changes: Sequence[StoredSchemaChange]) -> SchemaNameLineage:
        """Read the schema changes in the order given, each with the names that the side had before it.

        Args:
            schema_changes: The schema changes of the side, in the order in which it applied them.

        """
        names = [_SideNames()]
        for schema_change in schema_changes:
            names.append(self._names_after(before=names[-1], operations=schema_change.operations))
        return SchemaNameLineage(
            schema_change_ids=[schema_change.schema_change_id for schema_change in schema_changes], names=names
        )

    def _names_after(self, *, before: _SideNames, operations: Sequence[SchemaOperation]) -> _SideNames:
        kinds = dict(before.kinds)
        elements = dict(before.elements)
        kinds_no_longer_added: set[str] = set()
        newly_added_kinds: set[str] = set()
        elements_no_longer_added: set[_Element] = set()
        newly_added_elements: set[_Element] = set()

        for names in operation_names_after_load(operations=operations):
            operation = names.operation
            match operation.operation_type:
                case SchemaOperationType.NODE_ADD:
                    newly_added_kinds.add(operation.kind)
                case SchemaOperationType.NODE_REMOVE | SchemaOperationType.NODE_RENAME:
                    kind_now = names.kind if operation.operation_type == SchemaOperationType.NODE_RENAME else None
                    if operation.kind in before.added_kinds:
                        kinds_no_longer_added.add(operation.kind)
                        if kind_now is not None:
                            newly_added_kinds.add(kind_now)
                    elif (first_kind := before.first_kind(operation.kind)) is not None:
                        kinds[first_kind] = kind_now
                case SchemaOperationType.ELEMENT_ADD:
                    if (element := self._element(before=before, operation=operation)) is not None:
                        newly_added_elements.add(element)
                case SchemaOperationType.ELEMENT_REMOVE | SchemaOperationType.ELEMENT_PROPERTY:
                    is_rename = operation.property_name == SCHEMA_ELEMENT_NAME_PROPERTY
                    if operation.operation_type == SchemaOperationType.ELEMENT_PROPERTY and not is_rename:
                        continue
                    element = self._element(before=before, operation=operation)
                    if element is None:
                        continue
                    name_now = names.element_name if is_rename else None
                    if element in before.added_elements:
                        elements_no_longer_added.add(element)
                        if name_now is not None:
                            newly_added_elements.add(element._replace(name=name_now))
                    elif (first_name := before.first_element_name(element)) is not None:
                        elements[element._replace(name=first_name)] = name_now
                case _:
                    pass

        return _SideNames(
            kinds=kinds,
            added_kinds=(before.added_kinds - kinds_no_longer_added) | newly_added_kinds,
            elements=elements,
            added_elements=(before.added_elements - elements_no_longer_added) | newly_added_elements,
        )

    def _element(self, *, before: _SideNames, operation: SchemaOperation) -> _Element | None:
        """Return the element of an operation under the first name of its kind, or `None` for an element of a kind that the side added."""
        if operation.section is None or operation.element_name is None:
            return None
        first_kind = before.first_kind(operation.kind)
        if first_kind is None:
            return None
        return _Element(kind=first_kind, section=operation.section, name=operation.element_name)
