from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from infrahub.core.constants import RESTRICTED_NAMESPACES, HashableModelState, SchemaPathType
from infrahub.core.path import SchemaPath
from infrahub.core.schema import GenericSchema, NodeSchema
from infrahub.core.schema.cleared_fields import MIGRATE_FIELD
from infrahub.core.schema.migrate_entry import ElementMigrateEntry, KindMigrateEntry

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, Sequence

    from infrahub.core.schema import AttributeSchema, NodeExtensionSchema, RelationshipSchema, SchemaRoot
    from infrahub.core.schema.cleared_fields import SchemaFieldClears
    from infrahub.core.schema.schema_branch import SchemaBranch

    _Definition = NodeSchema | GenericSchema | AttributeSchema | RelationshipSchema
    _Entry = KindMigrateEntry | ElementMigrateEntry


@dataclass(frozen=True)
class _ElementName:
    kind: str
    field_name: str | None = None

    def __str__(self) -> str:
        return self.kind if self.field_name is None else f"{self.kind}.{self.field_name}"


@dataclass
class _Element:
    """One node, generic, attribute or relationship of the load, with every file that defines it."""

    name: _ElementName
    definitions: list[_Definition] = field(default_factory=list)
    stated_lists: list[tuple[_Entry, ...]] = field(default_factory=list)
    """The list that each file stating `migrate` gives, where a null is the empty list."""

    @property
    def is_absent(self) -> bool:
        return any(definition.state == HashableModelState.ABSENT for definition in self.definitions)

    @property
    def has_id(self) -> bool:
        return any(definition.id is not None for definition in self.definitions)

    @property
    def entries(self) -> list[_Entry]:
        entries: list[_Entry] = []
        for stated_list in self.stated_lists:
            entries.extend(entry for entry in stated_list if entry not in entries)
        return entries

    def previous_name(self, entry: _Entry) -> str:
        """Return the previous kind of a node or generic entry, or the previous field name of a field entry.

        Raises:
            TypeError: When a node or generic entry is given for an attribute or relationship.

        """
        if isinstance(entry, ElementMigrateEntry):
            return entry.name
        definition = self.definitions[0]
        if not isinstance(definition, NodeSchema | GenericSchema):
            raise TypeError(f"'{self.name}' is not a node or a generic")
        return f"{entry.namespace or definition.namespace}{entry.name or definition.name}"

    def current_name(self) -> str:
        return self.name.kind if self.name.field_name is None else self.name.field_name


@dataclass(frozen=True)
class _FileMigrateState:
    clears: frozenset[SchemaPath]
    values_set: frozenset[SchemaPath]
    extension_nulls: frozenset[SchemaPath]
    """Each `migrate: null` on a field of an extension, which the payload walk records as an ignored null."""

    @classmethod
    def from_clears(cls, file_clears: SchemaFieldClears) -> _FileMigrateState:
        return cls(
            clears=frozenset(path for path in file_clears.clears if path.property_name == MIGRATE_FIELD),
            values_set=frozenset(path for path in file_clears.values_set if path.property_name == MIGRATE_FIELD),
            extension_nulls=frozenset(path for path in file_clears.ignored if path.property_name == MIGRATE_FIELD),
        )

    def stated_list(self, path: SchemaPath, definition: _Definition) -> tuple[_Entry, ...] | None:
        """Return the list the file gives at the path, the empty list for a null, or None when the key is absent."""
        if path in self.clears:
            return ()
        if path in self.values_set:
            return tuple(definition.migrate or ())
        return None


class SchemaRenameFileChecker:
    """Refuses the `migrate` blocks of the submitted schema files that no lookup on the instance can make valid."""

    def check(
        self, branch_schema: SchemaBranch, schemas: Sequence[SchemaRoot], file_clears: Sequence[SchemaFieldClears]
    ) -> list[str]:
        """Return the errors of the files, given with what each file states, in load order.

        The branch schema is read only for the nodes of the files and the generics they inherit from, each looked up
        under its kind or a previous kind that its entries give.
        """
        states = [_FileMigrateState.from_clears(file_clears=clears) for clears in file_clears]
        elements = self._collect_elements(schemas=schemas, states=states)
        present = [element for element in elements.values() if not element.is_absent]
        absent = [element for element in elements.values() if element.is_absent]
        stating = [element for element in present if element.stated_lists]

        return [
            *self._id_and_migrate_errors(elements=stating),
            *self._empty_entry_errors(elements=stating),
            *self._own_name_errors(elements=stating),
            *self._duplicate_previous_name_errors(elements=stating),
            *self._reused_name_errors(present=present, stating=stating),
            *self._listed_and_absent_errors(absent=absent, stating=stating),
            *self._inherited_field_errors(branch_schema=branch_schema, schemas=schemas, states=states),
            *self._absent_element_errors(elements=elements.values()),
            *self._different_list_errors(elements=stating),
            *self._restricted_namespace_errors(elements=stating),
            *self._extension_errors(schemas=schemas, states=states),
        ]

    def _collect_elements(
        self, schemas: Sequence[SchemaRoot], states: Sequence[_FileMigrateState]
    ) -> dict[_ElementName, _Element]:
        elements: dict[_ElementName, _Element] = {}
        for schema, state in zip(schemas, states, strict=True):
            for name, path, definition in _definitions(schema=schema):
                element = elements.setdefault(name, _Element(name=name))
                element.definitions.append(definition)
                stated_list = state.stated_list(path=path, definition=definition)
                if stated_list is not None:
                    element.stated_lists.append(stated_list)
        return elements

    def _id_and_migrate_errors(self, elements: Sequence[_Element]) -> list[str]:
        # An empty list renames nothing, so a schema read back from the API, with an id and a null on every element, loads.
        return [
            f"{element.name}: 'id' and 'migrate' are both set, remove 'id'"
            for element in elements
            if element.has_id and element.entries
        ]

    def _empty_entry_errors(self, elements: Sequence[_Element]) -> list[str]:
        return [
            f"{element.name}: a 'migrate' entry needs 'name' or 'namespace'"
            for element in elements
            if any(_is_empty_kind_entry(entry) for entry in element.entries)
        ]

    def _own_name_errors(self, elements: Sequence[_Element]) -> list[str]:
        errors: list[str] = []
        for element in elements:
            current_name = element.current_name()
            if any(
                not _is_empty_kind_entry(entry) and element.previous_name(entry) == current_name
                for entry in element.entries
            ):
                errors.append(
                    f"{element.name}: 'migrate' lists the element's own name '{current_name}', remove the entry"
                )
        return errors

    def _duplicate_previous_name_errors(self, elements: Sequence[_Element]) -> list[str]:
        first_listed_by: dict[_ElementName, _Element] = {}
        errors: list[str] = []
        for element in elements:
            for previous in _listed_names(element=element):
                other = first_listed_by.setdefault(previous, element)
                if other is not element:
                    errors.append(
                        f"{element.name}: '{_bare_name(previous)}' is also listed in 'migrate' of '{other.name}', "
                        "remove it from one of the lists"
                    )
        return errors

    def _reused_name_errors(self, present: Sequence[_Element], stating: Sequence[_Element]) -> list[str]:
        listed_by: dict[_ElementName, _Element] = {}
        for element in stating:
            for previous in _listed_names(element=element):
                listed_by.setdefault(previous, element)
        errors: list[str] = []
        for element in present:
            other = listed_by.get(element.name)
            if other is not None and other is not element:
                errors.append(
                    f"{element.name}: '{element.current_name()}' is listed in 'migrate' of '{other.name}', "
                    "remove it from 'migrate' before reusing the name"
                )
        return errors

    def _listed_and_absent_errors(self, absent: Sequence[_Element], stating: Sequence[_Element]) -> list[str]:
        listed_by: dict[_ElementName, _Element] = {}
        for element in stating:
            for previous in _listed_names(element=element):
                listed_by.setdefault(previous, element)
        errors: list[str] = []
        for element in absent:
            other = listed_by.get(element.name)
            if other is not None:
                errors.append(
                    f"{element.name}: '{element.current_name()}' is listed in 'migrate' of '{other.name}' "
                    "and has 'state: absent', remove one of them"
                )
        return errors

    def _inherited_field_errors(
        self, branch_schema: SchemaBranch, schemas: Sequence[SchemaRoot], states: Sequence[_FileMigrateState]
    ) -> list[str]:
        file_fields: dict[str, set[str]] = {}
        absent_fields: dict[str, set[str]] = {}
        file_generics: dict[str, list[GenericSchema]] = {}
        for schema in schemas:
            for generic in schema.generics:
                file_generics.setdefault(generic.kind, []).append(generic)
                for _, definition in _fields(generic):
                    fields = absent_fields if definition.state == HashableModelState.ABSENT else file_fields
                    fields.setdefault(generic.kind, set()).add(definition.name)

        def stored_generic(generic_kind: str) -> GenericSchema | None:
            kinds = [kind for generic in file_generics.get(generic_kind, []) for kind in _kinds(generic)]
            stored = _stored_model(branch_schema=branch_schema, kinds=kinds or [generic_kind])
            return stored if isinstance(stored, GenericSchema) else None

        def fields_of(generic_kind: str) -> set[str]:
            # A load keeps a stored field that the generic's files leave out, unless they mark it absent.
            names = set(file_fields.get(generic_kind, set()))
            if (stored := stored_generic(generic_kind)) is not None:
                names.update(_field_names(stored))
            return names - absent_fields.get(generic_kind, set())

        def overridden_names(
            node: NodeSchema, stored_node: NodeSchema | GenericSchema, path_type: SchemaPathType
        ) -> set[str]:
            generic_names: set[str] = set()
            for generic_kind in node.inherit_from:
                if (stored := stored_generic(generic_kind)) is not None:
                    generic_names |= _local_names(model=stored, path_type=path_type)
            return _local_names(model=stored_node, path_type=path_type) & generic_names

        errors: dict[_ElementName, str] = {}
        for schema, state in zip(schemas, states, strict=True):
            for node in schema.nodes:
                stored_node = _stored_model(branch_schema=branch_schema, kinds=_kinds(node))
                for path_type, definition in _fields(node):
                    path = _field_path(path_type=path_type, kind=node.kind, field_name=definition.name)
                    stated_list = state.stated_list(path=path, definition=definition)
                    if not stated_list:
                        continue
                    # The stored node's own field that overrides a generic field of the same name is renamed with it.
                    stored_names = {definition.name, *(entry.name for entry in stated_list)}
                    if stored_node is not None and stored_names & overridden_names(node, stored_node, path_type):
                        continue
                    generic_kind = next(
                        (kind for kind in node.inherit_from if definition.name in fields_of(kind)), None
                    )
                    name = _ElementName(kind=node.kind, field_name=definition.name)
                    if generic_kind is not None and name not in errors:
                        errors[name] = (
                            f"{name}: '{definition.name}' is inherited from '{generic_kind}', "
                            "set 'migrate' on the generic"
                        )
        return list(errors.values())

    def _absent_element_errors(self, elements: Iterable[_Element]) -> list[str]:
        # A null or an empty list renames nothing, so only a list with entries is refused.
        return [
            f"{element.name}: 'migrate' cannot be set on an element marked absent, remove 'migrate'"
            for element in elements
            if any(
                definition.state == HashableModelState.ABSENT and definition.migrate
                for definition in element.definitions
            )
        ]

    def _different_list_errors(self, elements: Sequence[_Element]) -> list[str]:
        return [
            f"{element.name}: the files give different 'migrate' lists, give the same list in every file"
            for element in elements
            if len({tuple(sorted(stated_list)) for stated_list in element.stated_lists}) > 1
        ]

    def _restricted_namespace_errors(self, elements: Sequence[_Element]) -> list[str]:
        return [
            f"{element.name}: 'migrate' cannot name the restricted namespace '{entry.namespace}', remove the entry"
            for element in elements
            for entry in element.entries
            if isinstance(entry, KindMigrateEntry) and entry.namespace in RESTRICTED_NAMESPACES
        ]

    def _extension_errors(self, schemas: Sequence[SchemaRoot], states: Sequence[_FileMigrateState]) -> list[str]:
        errors: dict[_ElementName, str] = {}
        for schema, state in zip(schemas, states, strict=True):
            for extension in schema.extensions.nodes:
                for path_type, definition in _fields(extension):
                    path = _field_path(path_type=path_type, kind=extension.kind, field_name=definition.name)
                    stated = definition.migrate is not None or path in state.extension_nulls
                    name = _ElementName(kind=extension.kind, field_name=definition.name)
                    if stated and name not in errors:
                        errors[name] = (
                            f"{name}: 'migrate' is not accepted in 'extensions', "
                            "set it on the node or generic definition"
                        )
        return list(errors.values())


def _definitions(schema: SchemaRoot) -> Iterator[tuple[_ElementName, SchemaPath, _Definition]]:
    for node in _models(schema):
        yield (
            _ElementName(kind=node.kind),
            SchemaPath(path_type=SchemaPathType.NODE, schema_kind=node.kind, property_name=MIGRATE_FIELD),
            node,
        )
        for path_type, definition in _fields(node):
            yield (
                _ElementName(kind=node.kind, field_name=definition.name),
                _field_path(path_type=path_type, kind=node.kind, field_name=definition.name),
                definition,
            )


def _kinds(model: NodeSchema | GenericSchema) -> list[str]:
    """Return the kind of the definition, then each previous kind that its entries give."""
    return [
        model.kind,
        *(f"{entry.namespace or model.namespace}{entry.name or model.name}" for entry in model.migrate or []),
    ]


def _stored_model(branch_schema: SchemaBranch, kinds: list[str]) -> NodeSchema | GenericSchema | None:
    """Return the first node or generic stored on the branch under one of the kinds."""
    for kind in kinds:
        if branch_schema.has(name=kind):
            stored = branch_schema.get(name=kind, duplicate=False)
            if isinstance(stored, NodeSchema | GenericSchema):
                return stored
    return None


def _local_names(model: NodeSchema | GenericSchema, path_type: SchemaPathType) -> set[str]:
    if path_type == SchemaPathType.ATTRIBUTE:
        return set(model.local_attribute_names)
    return set(model.local_relationship_names)


def _models(schema: SchemaRoot) -> list[NodeSchema | GenericSchema]:
    return [*schema.nodes, *schema.generics]


def _fields(
    node: NodeSchema | GenericSchema | NodeExtensionSchema,
) -> Iterator[tuple[SchemaPathType, AttributeSchema | RelationshipSchema]]:
    for attribute in node.attributes:
        yield SchemaPathType.ATTRIBUTE, attribute
    for relationship in node.relationships:
        yield SchemaPathType.RELATIONSHIP, relationship


def _field_names(node: NodeSchema | GenericSchema) -> Iterator[str]:
    for _, definition in _fields(node):
        yield definition.name


def _field_path(path_type: SchemaPathType, kind: str, field_name: str) -> SchemaPath:
    return SchemaPath(path_type=path_type, schema_kind=kind, field_name=field_name, property_name=MIGRATE_FIELD)


def _is_empty_kind_entry(entry: _Entry) -> bool:
    return isinstance(entry, KindMigrateEntry) and entry.name is None and entry.namespace is None


def _listed_names(element: _Element) -> list[_ElementName]:
    """Return the previous names that the element lists, a kind for a node or generic and a field of its owner otherwise."""
    names: list[_ElementName] = []
    for entry in element.entries:
        if _is_empty_kind_entry(entry):
            continue
        previous = element.previous_name(entry)
        listed = (
            _ElementName(kind=previous)
            if element.name.field_name is None
            else _ElementName(kind=element.name.kind, field_name=previous)
        )
        if listed != element.name and listed not in names:
            names.append(listed)
    return names


def _bare_name(name: _ElementName) -> str:
    return name.kind if name.field_name is None else name.field_name
