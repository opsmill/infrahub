from __future__ import annotations

from dataclasses import dataclass, field
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

from infrahub_sdk.schema.generated.contract import READ_ONLY_FIELDS
from infrahub_sdk.schema.generated.write import (
    AttributeParametersWrite,
    AttributeSchemaBaseWrite,
    GenericAttributeWrite,
    GenericSchemaWrite,
    ListAttributeParametersWrite,
    ListAttributeWrite,
    NodeExtensionWrite,
    NodeSchemaWrite,
    NumberAttributeParametersWrite,
    NumberAttributeWrite,
    NumberPoolAttributeWrite,
    NumberPoolParametersWrite,
    RelationshipSchemaWrite,
    TextAttributeParametersWrite,
    TextAttributeWrite,
)
from pydantic import BaseModel, TypeAdapter, ValidationError

from infrahub.core.constants import HashableModelState, SchemaPathType
from infrahub.core.path import SchemaPath
from infrahub.core.schema import AttributeSchema, SchemaWarning, SchemaWarningKind, SchemaWarningType
from infrahub.core.schema.attribute_parameters import NumberPoolParameters, get_attribute_parameters_class_for_kind
from infrahub.core.schema.schema_element import SchemaElementType, StoredSchemaElement

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from infrahub.core.schema import MainSchemaTypes, RelationshipSchema
    from infrahub.core.schema.schema_branch import SchemaBranch

PARAMETERS_FIELD = "parameters"
PARAMETERS_PATH_PREFIX = f"{PARAMETERS_FIELD}."
OPTIONAL_FIELD = "optional"
# The load converts values such as "false" or 0 to a bool, so the recorded value is converted the same way.
_OPTIONAL_ADAPTER = TypeAdapter(bool)

CLEARABLE_FIELDS: Mapping[SchemaPathType, frozenset[str]] = MappingProxyType(
    {
        SchemaPathType.ATTRIBUTE: frozenset(
            {PARAMETERS_FIELD, "default_value", "computed_attribute", "enum", "container"}
        ),
        SchemaPathType.RELATIONSHIP: frozenset({"common_parent", "container"}),
    }
)
"""The fields that a schema file clears by setting them to null, per element type."""

MIGRATE_FIELD = "migrate"

REPLACED_LIST_FIELDS: Mapping[SchemaPathType, frozenset[str]] = MappingProxyType(
    {
        SchemaPathType.NODE: frozenset({MIGRATE_FIELD}),
        SchemaPathType.ATTRIBUTE: frozenset({MIGRATE_FIELD}),
        SchemaPathType.RELATIONSHIP: frozenset({MIGRATE_FIELD}),
    }
)
"""The list fields that a schema file replaces as a whole and clears by setting them to null or to an empty list.

A file that leaves out one of these keys keeps the stored list without a warning.
"""

DEPRECATED_PARAMETER_FIELDS = ("regex", "min_length", "max_length")
"""Top-level attribute fields that processing copies into the parameter of the same name when that parameter is unset."""


def _read_only_fields(*write_classes: type[BaseModel]) -> frozenset[str]:
    return frozenset().union(
        *(READ_ONLY_FIELDS.get(write_class.__name__, frozenset()) for write_class in write_classes)
    )


NODE_READ_ONLY_FIELDS = _read_only_fields(NodeSchemaWrite)
GENERIC_READ_ONLY_FIELDS = _read_only_fields(GenericSchemaWrite)
EXTENSION_READ_ONLY_FIELDS = _read_only_fields(NodeExtensionWrite)
ATTRIBUTE_READ_ONLY_FIELDS = _read_only_fields(
    AttributeSchemaBaseWrite,
    TextAttributeWrite,
    NumberAttributeWrite,
    ListAttributeWrite,
    NumberPoolAttributeWrite,
    GenericAttributeWrite,
)
RELATIONSHIP_READ_ONLY_FIELDS = _read_only_fields(RelationshipSchemaWrite)
PARAMETERS_READ_ONLY_FIELDS = _read_only_fields(
    AttributeParametersWrite,
    TextAttributeParametersWrite,
    NumberAttributeParametersWrite,
    ListAttributeParametersWrite,
    NumberPoolParametersWrite,
)


def _is_removed(element: dict[str, Any]) -> bool:
    # A removed element has no stored values left to keep or clear.
    return element.get("state") == HashableModelState.ABSENT.value


def _optional_value(value: Any) -> bool | None:
    if value is None:
        return None
    try:
        return _OPTIONAL_ADAPTER.validate_python(value)
    except ValidationError:
        return None


@dataclass
class _PayloadWalk:
    clears: list[SchemaPath] = field(default_factory=list)
    ignored: list[SchemaPath] = field(default_factory=list)
    values_set: set[SchemaPath] = field(default_factory=set)
    listed_elements: set[SchemaPath] = field(default_factory=set)
    optional_keys: list[tuple[str, str, bool | None]] = field(default_factory=list)
    stored_ids: dict[SchemaPath, str] = field(default_factory=dict)

    def walk_kind(self, definition: Any, kind: Any, read_only: frozenset[str], replaces_lists: bool = True) -> None:
        """Record what one node, generic or extension definition states.

        With `replaces_lists` False, as for an extension, a null on a replaced list field is recorded as ignored and a
        value is not recorded, so it never reaches the node or generic of the same kind.
        """
        if not isinstance(definition, dict) or not isinstance(kind, str):
            return
        self._record_id(path=SchemaPath(path_type=SchemaPathType.NODE, schema_kind=kind), definition=definition)
        for key, value in definition.items():
            if replaces_lists and key in REPLACED_LIST_FIELDS[SchemaPathType.NODE] and key not in read_only:
                self._record_replaced_list(
                    path=SchemaPath(path_type=SchemaPathType.NODE, schema_kind=kind, property_name=key), value=value
                )
            elif value is None and key not in read_only:
                self.ignored.append(
                    SchemaPath(path_type=SchemaPathType.NODE, schema_kind=kind, field_name=key, property_name=key)
                )
        for attribute in definition.get("attributes") or []:
            self._walk_attribute(kind=kind, attribute=attribute, replaces_lists=replaces_lists)
        for relationship in definition.get("relationships") or []:
            self._walk_relationship(kind=kind, relationship=relationship, replaces_lists=replaces_lists)

    def _walk_attribute(self, kind: str, attribute: Any, replaces_lists: bool) -> None:
        if not isinstance(attribute, dict) or not isinstance(name := attribute.get("name"), str):
            return
        if _is_removed(attribute):
            return
        self.listed_elements.add(SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind=kind, field_name=name))
        self._record_id(
            path=SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind=kind, field_name=name), definition=attribute
        )
        self.optional_keys.append((kind, name, _optional_value(attribute.get(OPTIONAL_FIELD))))

        def path(property_name: str) -> SchemaPath:
            return SchemaPath(
                path_type=SchemaPathType.ATTRIBUTE, schema_kind=kind, field_name=name, property_name=property_name
            )

        for key, value in attribute.items():
            if key in ATTRIBUTE_READ_ONLY_FIELDS:
                continue
            if key == PARAMETERS_FIELD and isinstance(value, dict):
                for parameter, parameter_value in value.items():
                    if parameter in PARAMETERS_READ_ONLY_FIELDS:
                        continue
                    self._record(path=path(f"{PARAMETERS_PATH_PREFIX}{parameter}"), value=parameter_value)
            elif key in DEPRECATED_PARAMETER_FIELDS and value is not None:
                self.values_set.add(path(f"{PARAMETERS_PATH_PREFIX}{key}"))
            elif key in CLEARABLE_FIELDS[SchemaPathType.ATTRIBUTE]:
                self._record(path=path(key), value=value)
            elif key in REPLACED_LIST_FIELDS[SchemaPathType.ATTRIBUTE]:
                if replaces_lists:
                    self._record_replaced_list(path=path(key), value=value)
                elif value is None:
                    self.ignored.append(path(key))
            elif value is None:
                self.ignored.append(path(key))

    def _walk_relationship(self, kind: str, relationship: Any, replaces_lists: bool) -> None:
        if not isinstance(relationship, dict) or not isinstance(name := relationship.get("name"), str):
            return
        if _is_removed(relationship):
            return
        self.listed_elements.add(SchemaPath(path_type=SchemaPathType.RELATIONSHIP, schema_kind=kind, field_name=name))
        self._record_id(
            path=SchemaPath(path_type=SchemaPathType.RELATIONSHIP, schema_kind=kind, field_name=name),
            definition=relationship,
        )
        for key, value in relationship.items():
            if key in RELATIONSHIP_READ_ONLY_FIELDS:
                continue
            path = SchemaPath(
                path_type=SchemaPathType.RELATIONSHIP, schema_kind=kind, field_name=name, property_name=key
            )
            if key in CLEARABLE_FIELDS[SchemaPathType.RELATIONSHIP]:
                self._record(path=path, value=value)
            elif key in REPLACED_LIST_FIELDS[SchemaPathType.RELATIONSHIP]:
                if replaces_lists:
                    self._record_replaced_list(path=path, value=value)
                elif value is None:
                    self.ignored.append(path)
            elif value is None:
                self.ignored.append(path)

    def _record_id(self, path: SchemaPath, definition: dict[str, Any]) -> None:
        if isinstance(stored_id := definition.get("id"), str):
            self.stored_ids[path] = stored_id

    def _record(self, path: SchemaPath, value: Any) -> None:
        if value is None:
            self.clears.append(path)
        else:
            self.values_set.add(path)

    def _record_replaced_list(self, path: SchemaPath, value: Any) -> None:
        # An empty list and a null both mean that the element has no entries, which is stored as null.
        self._record(path=path, value=None if value == [] else value)

    def result(self) -> SchemaFieldClears:
        return SchemaFieldClears(
            clears=tuple(self.clears),
            ignored=tuple(self.ignored),
            values_set=frozenset(self.values_set),
            listed_elements=frozenset(self.listed_elements),
            optional_keys=tuple(self.optional_keys),
            stored_ids=tuple(self.stored_ids.items()),
        )


@dataclass(frozen=True)
class SchemaFieldClears:
    """The nulls, values, listed elements and `optional` keys of the schema files of one load."""

    clears: tuple[SchemaPath, ...] = ()
    """Each null on a field that a null clears, and each null or empty list on a list field that the file replaces.

    An extension replaces no list, so its null on such a field is in `ignored` instead.
    """

    ignored: tuple[SchemaPath, ...] = ()
    """Each null on a field that a null does not clear."""

    values_set: frozenset[SchemaPath] = frozenset()
    """Each clearable field set to a value, where a deprecated top-level field counts as its parameter."""

    listed_elements: frozenset[SchemaPath] = frozenset()
    """Each attribute and relationship that the files list, without a property name."""

    optional_keys: tuple[tuple[str, str, bool | None], ...] = ()
    """The kind, name and `optional` value of each attribute, with None when the key is missing."""

    stored_ids: tuple[tuple[SchemaPath, str], ...] = ()
    """The `id` that the files give a node, generic, attribute or relationship, keyed by its path without a property name."""


class SchemaFieldClearsReader:
    """Reads what the schema files of one load state, from their keys and not from any stored schema."""

    def read(self, payloads: Sequence[Mapping[str, Any]]) -> SchemaFieldClears:
        """Return the nulls, values, listed elements and `optional` keys of the files, given in load order.

        A null that a later file overrides with a value is not a clear, and the last `optional` value that a file states wins.
        """
        return self.combine(file_clears=self.read_files(payloads=payloads))

    def combine(self, file_clears: Sequence[SchemaFieldClears]) -> SchemaFieldClears:
        """Return what the files state together, given one result per file in load order.

        A null that a later file overrides with a value is not a clear, and the last `optional` value that a file states wins.
        """
        combined = SchemaFieldClears()
        for clears in file_clears:
            combined = self._combine(earlier=combined, later=clears)
        return combined

    def read_files(self, payloads: Sequence[Mapping[str, Any]]) -> list[SchemaFieldClears]:
        """Return what each file states on its own, one result per file in load order."""
        return [self._read_file(payload=payload) for payload in payloads]

    def _read_file(self, payload: Mapping[str, Any]) -> SchemaFieldClears:
        walk = _PayloadWalk()
        for node in payload.get("nodes") or []:
            if isinstance(node, dict):
                walk.walk_kind(
                    definition=node, kind=f"{node.get('namespace')}{node.get('name')}", read_only=NODE_READ_ONLY_FIELDS
                )
        for generic in payload.get("generics") or []:
            if isinstance(generic, dict):
                walk.walk_kind(
                    definition=generic,
                    kind=f"{generic.get('namespace')}{generic.get('name')}",
                    read_only=GENERIC_READ_ONLY_FIELDS,
                )
        extensions = payload.get("extensions")
        if isinstance(extensions, dict):
            for extension in extensions.get("nodes") or []:
                if isinstance(extension, dict):
                    walk.walk_kind(
                        definition=extension,
                        kind=extension.get("kind"),
                        read_only=EXTENSION_READ_ONLY_FIELDS,
                        replaces_lists=False,
                    )
        return walk.result()

    def _combine(self, earlier: SchemaFieldClears, later: SchemaFieldClears) -> SchemaFieldClears:
        optional_keys: dict[tuple[str, str], bool | None] = {
            (kind, name): value for kind, name, value in earlier.optional_keys
        }
        for kind, name, value in later.optional_keys:
            if value is not None or (kind, name) not in optional_keys:
                optional_keys[kind, name] = value
        return SchemaFieldClears(
            clears=(*(path for path in earlier.clears if not self._sets_value(clears=later, path=path)), *later.clears),
            ignored=(*earlier.ignored, *later.ignored),
            values_set=earlier.values_set | later.values_set,
            listed_elements=earlier.listed_elements | later.listed_elements,
            optional_keys=tuple((kind, name, value) for (kind, name), value in optional_keys.items()),
            stored_ids=tuple({**dict(earlier.stored_ids), **dict(later.stored_ids)}.items()),
        )

    @staticmethod
    def _sets_value(clears: SchemaFieldClears, path: SchemaPath) -> bool:
        """Return whether the file sets the field of the path, or any parameter when the path is `parameters`."""
        if path in clears.values_set:
            return True
        if path.property_name != PARAMETERS_FIELD:
            return False
        return any(
            value.path_type == path.path_type
            and value.schema_kind == path.schema_kind
            and value.field_name == path.field_name
            and (value.property_name or "").startswith(PARAMETERS_PATH_PREFIX)
            for value in clears.values_set
        )


@dataclass(frozen=True)
class SchemaFieldClearResult:
    """What clearing the nulls of the schema files changed, and what it did not clear."""

    cleared: frozenset[SchemaPath]
    """Each path set to the value of a field that was never set, including each parameter and deprecated field of a cleared `parameters`."""

    warnings: list[SchemaWarning]
    """The warnings about the nulls that were not cleared, and about the stored values kept because the files leave out their keys."""


class SchemaFieldClearer:
    """Applies the nulls of the schema files to the schema they are loaded into, and reports what it did not clear."""

    def apply(self, before: SchemaBranch, candidate: SchemaBranch, clears: SchemaFieldClears) -> SchemaFieldClearResult:
        """Clear the fields of `candidate` that the files set to null, and set `optional` on each attribute they list.

        `before` is the schema before the load and is never changed.
        """
        stored = _StoredSchema(schema=before, stored_ids=dict(clears.stored_ids))
        cleared, number_pool_warnings = self._clear(candidate=candidate, paths=clears.clears)
        self._set_optional(stored=stored, candidate=candidate, optional_keys=clears.optional_keys)
        return SchemaFieldClearResult(
            cleared=frozenset(cleared),
            warnings=[
                *number_pool_warnings,
                *self._ignored_warnings(paths=clears.ignored),
                *self._kept_value_warnings(stored=stored, candidate=candidate, clears=clears),
            ],
        )

    def _clear(
        self, candidate: SchemaBranch, paths: tuple[SchemaPath, ...]
    ) -> tuple[set[SchemaPath], list[SchemaWarning]]:
        cleared: set[SchemaPath] = set()
        number_pool_attributes: list[tuple[str, str]] = []
        for kind, kind_paths in _group_by_kind(paths).items():
            if not candidate.has(name=kind):
                continue
            node = candidate.get(name=kind)
            cleared_before = len(cleared)
            for path in kind_paths:
                if path.path_type == SchemaPathType.NODE:
                    if path.property_name in REPLACED_LIST_FIELDS[SchemaPathType.NODE]:
                        setattr(node, path.property_name, None)
                        cleared.add(path)
                elif path.path_type == SchemaPathType.ATTRIBUTE:
                    attribute = node.get_attribute_or_none(name=path.field_name or "")
                    if attribute is None:
                        continue
                    if _is_parameters_path(path) and isinstance(attribute.parameters, NumberPoolParameters):
                        if (kind, attribute.name) not in number_pool_attributes:
                            number_pool_attributes.append((kind, attribute.name))
                        continue
                    cleared.update(
                        path.model_copy(update={"property_name": property_name})
                        for property_name in self._clear_attribute_field(attribute=attribute, path=path)
                    )
                elif path.path_type == SchemaPathType.RELATIONSHIP:
                    relationship = node.get_relationship_or_none(name=path.field_name or "")
                    if relationship is None or path.property_name not in (
                        CLEARABLE_FIELDS[SchemaPathType.RELATIONSHIP]
                        | REPLACED_LIST_FIELDS[SchemaPathType.RELATIONSHIP]
                    ):
                        continue
                    setattr(relationship, path.property_name, None)
                    cleared.add(path)
            if len(cleared) != cleared_before:
                candidate.set(name=kind, schema=node)

        warnings = [
            SchemaWarning(
                type=SchemaWarningType.IGNORED_VALUE,
                kinds=[SchemaWarningKind(kind=kind, field=attribute_name)],
                message=(
                    f"The parameters of the NumberPool attribute '{attribute_name}' cannot be cleared, "
                    "the submitted value is ignored"
                ),
            )
            for kind, attribute_name in number_pool_attributes
        ]
        return cleared, warnings

    def _clear_attribute_field(self, attribute: AttributeSchema, path: SchemaPath) -> list[str]:
        """Clear one field of an attribute and return the property names it set."""
        property_name = path.property_name or ""
        if property_name == PARAMETERS_FIELD:
            attribute.parameters = get_attribute_parameters_class_for_kind(attribute.kind)()
            for deprecated_field in DEPRECATED_PARAMETER_FIELDS:
                setattr(attribute, deprecated_field, None)
            return [
                PARAMETERS_FIELD,
                *(f"{PARAMETERS_PATH_PREFIX}{parameter}" for parameter in _parameter_fields(attribute.parameters)),
                *DEPRECATED_PARAMETER_FIELDS,
            ]
        if property_name.startswith(PARAMETERS_PATH_PREFIX):
            parameter = property_name.removeprefix(PARAMETERS_PATH_PREFIX)
            if parameter not in _parameter_fields(attribute.parameters):
                return []
            setattr(attribute.parameters, parameter, None)
            if parameter not in DEPRECATED_PARAMETER_FIELDS:
                return [property_name]
            setattr(attribute, parameter, None)
            return [property_name, parameter]
        if property_name in CLEARABLE_FIELDS[SchemaPathType.ATTRIBUTE] | REPLACED_LIST_FIELDS[SchemaPathType.ATTRIBUTE]:
            setattr(attribute, property_name, None)
            return [property_name]
        return []

    def _set_optional(
        self, stored: _StoredSchema, candidate: SchemaBranch, optional_keys: tuple[tuple[str, str, bool | None], ...]
    ) -> None:
        keys_by_kind: dict[str, list[tuple[str, bool | None]]] = {}
        for kind, name, value in optional_keys:
            keys_by_kind.setdefault(kind, []).append((name, value))

        for kind, keys in keys_by_kind.items():
            if not candidate.has(name=kind):
                continue
            node = candidate.get(name=kind)
            changed = False
            for name, value in keys:
                attribute = node.get_attribute_or_none(name=name)
                if attribute is None:
                    continue
                optional = value
                if optional is None:
                    stored_attribute = stored.get_element(
                        SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind=kind, field_name=name)
                    )
                    optional = stored_attribute.optional if isinstance(stored_attribute, AttributeSchema) else None
                if optional is None or attribute.optional == optional:
                    continue
                attribute.optional = optional
                changed = True
            if changed:
                candidate.set(name=kind, schema=node)

    def _ignored_warnings(self, paths: tuple[SchemaPath, ...]) -> list[SchemaWarning]:
        grouped: dict[str, list[SchemaWarningKind]] = {}
        for path in paths:
            kinds = grouped.setdefault(path.property_name or "", [])
            kind = SchemaWarningKind(
                kind=path.schema_kind, field=None if path.path_type == SchemaPathType.NODE else path.field_name
            )
            if kind not in kinds:
                kinds.append(kind)
        return [
            SchemaWarning(
                type=SchemaWarningType.IGNORED_VALUE,
                kinds=kinds,
                message=f"'{field_name}' cannot be cleared with null, the submitted value is ignored",
            )
            for field_name, kinds in grouped.items()
        ]

    def _kept_value_warnings(
        self, stored: _StoredSchema, candidate: SchemaBranch, clears: SchemaFieldClears
    ) -> list[SchemaWarning]:
        stated = {*clears.clears, *clears.values_set}
        grouped: dict[str, list[SchemaWarningKind]] = {}
        for element in sorted(
            clears.listed_elements, key=lambda path: (path.schema_kind, path.path_type.value, path.field_name or "")
        ):
            for field_path in self._kept_field_paths(stored=stored, candidate=candidate, element=element):
                if element.model_copy(update={"property_name": field_path}) in stated:
                    continue
                grouped.setdefault(field_path, []).append(
                    SchemaWarningKind(kind=element.schema_kind, field=element.field_name)
                )
        return [
            SchemaWarning(
                type=SchemaWarningType.KEPT_VALUE,
                kinds=kinds,
                message=(f"'{field_path}' is not in the file and keeps its stored value, set it to null to remove it"),
            )
            for field_path, kinds in sorted(grouped.items())
        ]

    def _kept_field_paths(self, stored: _StoredSchema, candidate: SchemaBranch, element: SchemaPath) -> list[str]:
        """Return each clearable field path of an element that holds a value in `candidate`.

        Returns nothing for a new element or an element of a removed node or generic, and never returns the
        parameters of a `NumberPool` attribute.
        """
        if not candidate.has(name=element.schema_kind):
            return []
        candidate_node = candidate.get(name=element.schema_kind, duplicate=False)
        if candidate_node.state == HashableModelState.ABSENT:
            return []
        before_element = stored.get_element(element)
        candidate_element = _find_element(node=candidate_node, path=element)
        if before_element is None or candidate_element is None:
            return []

        values: dict[str, object] = {
            field_name: getattr(candidate_element, field_name)
            for field_name in CLEARABLE_FIELDS[element.path_type]
            if field_name != PARAMETERS_FIELD
        }
        parameters = candidate_element.parameters if isinstance(candidate_element, AttributeSchema) else None
        if isinstance(parameters, BaseModel) and not isinstance(parameters, NumberPoolParameters):
            values.update(
                {
                    f"{PARAMETERS_PATH_PREFIX}{parameter}": getattr(parameters, parameter)
                    for parameter in _parameter_fields(parameters)
                }
            )
        return [field_path for field_path, value in values.items() if value is not None]


class _StoredSchema:
    """The schema before the load, where an element is found by the `id` the files give it, otherwise by its name.

    A file renames a node or an element by giving its stored `id` with a new name.
    """

    def __init__(self, schema: SchemaBranch, stored_ids: dict[SchemaPath, str]) -> None:
        self.schema = schema
        self.stored_ids = stored_ids
        self.elements_by_id = schema.get_schema_element_ids() if stored_ids else {}

    def get_element(self, path: SchemaPath) -> AttributeSchema | RelationshipSchema | None:
        """Return the stored attribute or relationship of the path, which carries no property name."""
        element_type = (
            SchemaElementType.ATTRIBUTE
            if path.path_type == SchemaPathType.ATTRIBUTE
            else SchemaElementType.RELATIONSHIP
        )
        kind, name = path.schema_kind, path.field_name
        if (element := self._stored_element(path=path, element_types=(element_type,))) is not None:
            kind, name = element.kind, element.field_name
        elif (
            node := self._stored_element(
                path=SchemaPath(path_type=SchemaPathType.NODE, schema_kind=path.schema_kind),
                element_types=(SchemaElementType.NODE, SchemaElementType.GENERIC),
            )
        ) is not None:
            kind = node.kind
        if not self.schema.has(name=kind):
            return None
        return _find_element(
            node=self.schema.get(name=kind, duplicate=False),
            path=SchemaPath(path_type=path.path_type, schema_kind=kind, field_name=name),
        )

    def _stored_element(
        self, path: SchemaPath, element_types: tuple[SchemaElementType, ...]
    ) -> StoredSchemaElement | None:
        stored_id = self.stored_ids.get(path)
        element = self.elements_by_id.get(stored_id) if stored_id is not None else None
        return element if element is not None and element.element_type in element_types else None


def _group_by_kind(paths: tuple[SchemaPath, ...]) -> dict[str, list[SchemaPath]]:
    grouped: dict[str, list[SchemaPath]] = {}
    for path in paths:
        grouped.setdefault(path.schema_kind, []).append(path)
    return grouped


def _parameter_fields(parameters: BaseModel) -> list[str]:
    return [name for name in type(parameters).model_fields if name not in PARAMETERS_READ_ONLY_FIELDS]


def _is_parameters_path(path: SchemaPath) -> bool:
    property_name = path.property_name or ""
    return property_name == PARAMETERS_FIELD or property_name.startswith(PARAMETERS_PATH_PREFIX)


def _find_element(node: MainSchemaTypes, path: SchemaPath) -> AttributeSchema | RelationshipSchema | None:
    if path.path_type == SchemaPathType.ATTRIBUTE:
        return node.get_attribute_or_none(name=path.field_name or "")
    if path.path_type == SchemaPathType.RELATIONSHIP:
        return node.get_relationship_or_none(name=path.field_name or "")
    return None
