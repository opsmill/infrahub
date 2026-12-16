from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from infrahub.core.constants import SchemaPathType
from infrahub.core.path import SchemaPath
from infrahub.core.schema import GenericSchema, NodeSchema, SchemaWarning, SchemaWarningKind, SchemaWarningType
from infrahub.core.schema.migrate_entry import ElementMigrateEntry, KindMigrateEntry
from infrahub.core.schema.schema_element import SchemaElementType

if TYPE_CHECKING:
    from collections.abc import Iterator

    from infrahub.core.schema import AttributeSchema, MainSchemaTypes, RelationshipSchema, SchemaRoot
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema.schema_element import StoredSchemaElement

    _Definition = NodeSchema | GenericSchema | AttributeSchema | RelationshipSchema

MIGRATE_NOT_FOUND_MESSAGE = (
    "No previous name in 'migrate' was found, so the elements are created. This is expected on a new environment; "
    "on an environment that has the previous names, check the entries for a typo"
)

_PATH_TYPES: dict[SchemaElementType, SchemaPathType] = {
    SchemaElementType.NODE: SchemaPathType.NODE,
    SchemaElementType.GENERIC: SchemaPathType.NODE,
    SchemaElementType.ATTRIBUTE: SchemaPathType.ATTRIBUTE,
    SchemaElementType.RELATIONSHIP: SchemaPathType.RELATIONSHIP,
}


@dataclass(frozen=True)
class SchemaRenameResolution:
    schemas: list[SchemaRoot]
    """Copies of the files, with `id` set on each matched element and every definition of it."""

    resolved_ids: dict[SchemaPath, str]
    """The `id` set per element, keyed by path type, kind in the file and field name, with no property name."""

    warnings: list[SchemaWarning]
    errors: list[str]


@dataclass(frozen=True)
class _ElementKey:
    element_type: SchemaElementType
    kind: str
    """The kind in the file, which is the kind after the load."""

    field_name: str | None = None

    @property
    def current_name(self) -> str:
        return self.kind if self.field_name is None else self.field_name

    def __str__(self) -> str:
        return self.kind if self.field_name is None else f"{self.kind}.{self.field_name}"


@dataclass
class _Element:
    """One node, generic, attribute or relationship of the load, with every file definition of it."""

    key: _ElementKey
    owner: _ElementKey | None
    """The node or generic that holds an attribute or relationship; None for a node or generic."""

    definitions: list[_Definition] = field(default_factory=list)

    @property
    def stored_id(self) -> str | None:
        return next((definition.id for definition in self.definitions if definition.id is not None), None)

    def previous_names(self) -> list[str]:
        """Return the distinct previous names that the entries of every definition give, in file order."""
        names: list[str] = []
        for definition in self.definitions:
            for entry in definition.migrate or []:
                name = self._previous_name(definition=definition, entry=entry)
                if name is not None and name != self.key.current_name and name not in names:
                    names.append(name)
        return names

    @staticmethod
    def _previous_name(definition: _Definition, entry: KindMigrateEntry | ElementMigrateEntry) -> str | None:
        if isinstance(entry, ElementMigrateEntry):
            return entry.name
        if not isinstance(definition, NodeSchema | GenericSchema) or (entry.name is None and entry.namespace is None):
            return None
        return f"{entry.namespace or definition.namespace}{entry.name or definition.name}"


@dataclass(frozen=True)
class _Match:
    previous_name: str
    stored_id: str


class SchemaRenameResolver:
    """Resolves the `migrate` entries of the submitted schema files to the stored `id` of the elements they rename."""

    def resolve(self, branch_schema: SchemaBranch, schemas: list[SchemaRoot]) -> SchemaRenameResolution:
        """Return copies of the files with the matched `id` set, and the warnings and errors of the resolution.

        Only the entries in the files are read, never the entries stored on the branch.
        """
        copies = [schema.model_copy(deep=True) for schema in schemas]
        elements = _collect_elements(schemas=copies)
        stored_elements = branch_schema.get_schema_element_ids()
        ids_by_element = {
            _ElementKey(element_type=stored.element_type, kind=stored.kind, field_name=stored.field_name): stored_id
            for stored_id, stored in stored_elements.items()
        }

        resolved_ids: dict[SchemaPath, str] = {}
        warnings: list[SchemaWarning] = []
        not_found: list[SchemaWarningKind] = []
        errors: list[str] = []

        # Owners come first, so that their fields are looked up under the kind the owner had before the load.
        ordered = sorted(elements.values(), key=lambda element: element.key.field_name is not None)
        for element in ordered:
            previous_names = element.previous_names()
            if not previous_names:
                continue
            stored_kind = self._stored_kind(element=element, elements=elements, stored_elements=stored_elements)
            matches = [
                _Match(previous_name=name, stored_id=stored_id)
                for name in previous_names
                if (stored_id := ids_by_element.get(_previous_key(element=element, kind=stored_kind, name=name)))
                is not None
            ]
            current_exists = self._current_exists(branch_schema=branch_schema, element=element, stored_kind=stored_kind)
            warning_kind = SchemaWarningKind(kind=element.key.kind, field=element.key.field_name)

            if matches and current_exists:
                errors.extend(
                    f"{element.key}: both '{match.previous_name}' and '{element.key.current_name}' exist, "
                    "remove one of them or the 'migrate' entry"
                    for match in matches
                )
            elif len(matches) > 1:
                errors.extend(
                    f"{element.key}: 'migrate' matches both '{matches[0].previous_name}' and '{match.previous_name}', "
                    "keep only the entry of the element to rename"
                    for match in matches[1:]
                )
            elif matches:
                match = matches[0]
                for definition in element.definitions:
                    definition.id = match.stored_id
                resolved_ids[_record_path(element.key)] = match.stored_id
                warnings.append(
                    SchemaWarning(
                        type=SchemaWarningType.RENAMED,
                        kinds=[warning_kind],
                        message=f"Renamed from '{match.previous_name}' through 'migrate'",
                    )
                )
            elif not current_exists and (
                inherited := self._inherited_previous_names(
                    branch_schema=branch_schema,
                    element=element,
                    stored_kind=stored_kind,
                    previous_names=previous_names,
                )
            ):
                errors.extend(
                    f"{element.key}: '{name}' is inherited from '{generic_kind}', and 'migrate' cannot move a field "
                    "from a generic to a node, remove the entry"
                    for name, generic_kind in inherited
                )
            elif not current_exists:
                not_found.append(warning_kind)

        if not_found:
            warnings.append(
                SchemaWarning(
                    type=SchemaWarningType.MIGRATE_NOT_FOUND, kinds=not_found, message=MIGRATE_NOT_FOUND_MESSAGE
                )
            )
        return SchemaRenameResolution(schemas=copies, resolved_ids=resolved_ids, warnings=warnings, errors=errors)

    @staticmethod
    def _stored_kind(
        element: _Element,
        elements: dict[_ElementKey, _Element],
        stored_elements: dict[str, StoredSchemaElement],
    ) -> str:
        """Return the kind that holds the element on the branch before the load.

        For an attribute or relationship, this is the stored kind of the owner's `id`, which an owner renamed
        through its own entries already carries, else the owner's kind in the file.
        """
        if element.owner is None:
            return element.key.kind
        owner_id = elements[element.owner].stored_id
        stored_owner = stored_elements.get(owner_id) if owner_id is not None else None
        if stored_owner is not None and stored_owner.element_type == element.owner.element_type:
            return stored_owner.kind
        return element.owner.kind

    @staticmethod
    def _current_exists(branch_schema: SchemaBranch, element: _Element, stored_kind: str) -> bool:
        if element.key.field_name is None:
            return branch_schema.has(name=element.key.kind)
        if not branch_schema.has(name=stored_kind):
            return False
        stored = branch_schema.get(name=stored_kind, duplicate=False)
        return element.key.field_name in {*stored.local_attribute_names, *stored.local_relationship_names}

    @staticmethod
    def _inherited_previous_names(
        branch_schema: SchemaBranch, element: _Element, stored_kind: str, previous_names: list[str]
    ) -> list[tuple[str, str]]:
        """Return each previous name that the stored node inherits, with the generic it is inherited from."""
        if element.key.field_name is None or not branch_schema.has(name=stored_kind):
            return []
        stored = branch_schema.get(name=stored_kind, duplicate=False)
        if not isinstance(stored, NodeSchema):
            return []
        inherited: list[tuple[str, str]] = []
        for name in previous_names:
            if name not in _field_names(model=stored, element_type=element.key.element_type, inherited=True):
                continue
            generic_kind = next(
                (
                    kind
                    for kind in stored.inherit_from
                    if branch_schema.has(name=kind)
                    and name
                    in _field_names(
                        model=branch_schema.get(name=kind, duplicate=False), element_type=element.key.element_type
                    )
                ),
                None,
            )
            if generic_kind is not None:
                inherited.append((name, generic_kind))
        return inherited


def _collect_elements(schemas: list[SchemaRoot]) -> dict[_ElementKey, _Element]:
    elements: dict[_ElementKey, _Element] = {}
    for schema in schemas:
        for key, owner, definition in _definitions(schema=schema):
            elements.setdefault(key, _Element(key=key, owner=owner)).definitions.append(definition)
    return elements


def _definitions(schema: SchemaRoot) -> Iterator[tuple[_ElementKey, _ElementKey | None, _Definition]]:
    models: list[tuple[SchemaElementType, NodeSchema | GenericSchema]] = [
        *((SchemaElementType.NODE, node) for node in schema.nodes),
        *((SchemaElementType.GENERIC, generic) for generic in schema.generics),
    ]
    for element_type, model in models:
        owner = _ElementKey(element_type=element_type, kind=model.kind)
        yield owner, None, model
        for attribute in model.attributes:
            yield (
                _ElementKey(element_type=SchemaElementType.ATTRIBUTE, kind=model.kind, field_name=attribute.name),
                owner,
                attribute,
            )
        for relationship in model.relationships:
            yield (
                _ElementKey(element_type=SchemaElementType.RELATIONSHIP, kind=model.kind, field_name=relationship.name),
                owner,
                relationship,
            )


def _field_names(model: MainSchemaTypes, element_type: SchemaElementType, inherited: bool | None = None) -> set[str]:
    """Return the attribute or relationship names of the model, only the inherited ones or the local ones if asked."""
    fields = model.attributes if element_type == SchemaElementType.ATTRIBUTE else model.relationships
    return {definition.name for definition in fields if inherited is None or definition.inherited == inherited}


def _previous_key(element: _Element, kind: str, name: str) -> _ElementKey:
    """Return the stored element that a previous name refers to, looked up on the stored kind for a field."""
    if element.key.field_name is None:
        return _ElementKey(element_type=element.key.element_type, kind=name)
    return _ElementKey(element_type=element.key.element_type, kind=kind, field_name=name)


def _record_path(key: _ElementKey) -> SchemaPath:
    return SchemaPath(path_type=_PATH_TYPES[key.element_type], schema_kind=key.kind, field_name=key.field_name)
