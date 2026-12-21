from __future__ import annotations

import copy
import functools
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from infrahub_sdk.schema.generated.contract import KEEP_IN_EXPORT_FIELDS
from infrahub_sdk.schema.generated.write import GenericSchemaWrite, NodeSchemaWrite, RelationshipSchemaWrite

from infrahub import __version__
from infrahub.core.constants import (
    OBJECT_TEMPLATE_RELATIONSHIP_NAME,
    PROFILE_NODE_RELATIONSHIP_IDENTIFIER,
    PROFILES_RELATIONSHIP_NAME,
    RESTRICTED_NAMESPACES,
    RelationshipKind,
)
from infrahub.core.constants.schema import PARENT_CHILD_IDENTIFIER
from infrahub.core.schema import GenericSchema, NodeSchema, SchemaRoot, core_models, internal_schema
from infrahub.core.schema.attribute_parameters import get_attribute_parameters_class_for_kind
from infrahub.core.schema.basenode_schema import AttributePathParsingError
from infrahub.core.schema.definitions.deprecated import deprecated_models
from infrahub.core.schema.definitions.internal import (
    attribute_schema,
    generic_schema,
    node_schema,
    relationship_schema,
)
from infrahub.core.schema.node_inheritance_handler import PROPERTIES_INHERITED_FROM_GENERIC
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.exceptions import SchemaNamespaceNotFoundError, SchemaNotFoundError, ValidationError
from infrahub.log import get_logger
from infrahub.schema.export.models import SCHEMA_FILE_FORMAT_VERSION, SchemaExportDocument, SchemaExportMode

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping

    from infrahub_sdk.schema.generated.write import AttributeSchemaWrite
    from pydantic import BaseModel

    from infrahub.core.schema.definitions.internal import SchemaNode as SchemaDefinition

log = get_logger()

DEPRECATED_ATTRIBUTE_PARAMETER_FIELDS = ("regex", "min_length", "max_length")
"""Top-level attribute fields that processing keeps equal to the field of the same name in `parameters`."""

NUMBER_POOL_START_FIELD = "start_range"
NUMBER_POOL_END_FIELD = "end_range"

ATTRIBUTES_FIELD = "attributes"
RELATIONSHIPS_FIELD = "relationships"
CONTAINERS_FIELD = "containers"
PARAMETERS_FIELD = "parameters"
ID_FIELD = "id"
CHOICES_FIELD = "choices"
STATE_FIELD = "state"
ELEMENT_COLLECTIONS = (ATTRIBUTES_FIELD, RELATIONSHIPS_FIELD)

INSTANCE_FIELDS = (ID_FIELD, STATE_FIELD)
"""Fields that no export writes: an ID matches nothing on another instance, and a stored element is always present."""

FULL_MODE_ONLY_FIELDS: frozenset[str] = frozenset({"default_filter"})
"""Deprecated fields of a node or generic that only a `FULL` export writes, although a load then lacks them."""

GENERATED_RELATIONSHIPS: frozenset[tuple[str, str, str]] = frozenset(
    {
        (RelationshipKind.GROUP.value, "member_of_groups", "group_member"),
        (RelationshipKind.GROUP.value, "subscriber_of_groups", "group_subscriber"),
        (RelationshipKind.HIERARCHY.value, "parent", PARENT_CHILD_IDENTIFIER),
        (RelationshipKind.HIERARCHY.value, "children", PARENT_CHILD_IDENTIFIER),
        (RelationshipKind.PROFILE.value, PROFILES_RELATIONSHIP_NAME, PROFILE_NODE_RELATIONSHIP_IDENTIFIER),
        (RelationshipKind.TEMPLATE.value, OBJECT_TEMPLATE_RELATIONSHIP_NAME, "node__objecttemplate"),
    }
)
"""Kind, name and identifier of each relationship that processing adds to nodes and generics.

A relationship the schema owner defined with one of these kinds, but another name or identifier, is exported.
A stored relationship with one of these keys is exported only when processing does not give it again as stored.
"""

CANDIDATE_LOAD_ERRORS: tuple[type[Exception], ...] = (
    ValueError,
    ValidationError,
    SchemaNotFoundError,
    AttributePathParsingError,
)
"""Errors that loading and processing an exported document raises when the document cannot be loaded."""


def is_generated_relationship(relationship: Mapping[str, Any]) -> bool:
    """Return whether a dumped relationship has the kind, name and identifier of one that processing adds."""
    key = (RelationshipKind(relationship["kind"]).value, relationship["name"], relationship["identifier"])
    return key in GENERATED_RELATIONSHIPS


GeneratedRelationships = dict[str, list[dict[str, Any]]]
"""The exported relationships that match a generated one, by the kind of the node or generic that holds them."""

GENERATED_RELATIONSHIP_KEPT_FIELDS = frozenset({"direction"})
"""Optional fields a written generated relationship keeps, because `parent` and `children` share an identifier."""

ORDER_WEIGHT_FIELD = "order_weight"


CORE_SCHEMA_DEFINITIONS = (internal_schema, core_models, deprecated_models)
CORE_SCHEMA_BASELINE_NAME = "core-schema-baseline"


def _defined_kinds(definitions: Iterable[Mapping[str, Any]]) -> frozenset[str]:
    return frozenset(
        f"{element['namespace']}{element['name']}"
        for schema in definitions
        for element_type in ("nodes", "generics")
        for element in schema.get(element_type, [])
    )


CORE_SCHEMA_KINDS = _defined_kinds(CORE_SCHEMA_DEFINITIONS)
"""Kinds of the nodes and generics that Infrahub defines, whatever their namespace."""


def build_core_schema_baseline(name: str) -> SchemaBranch:
    """Return a new processed schema that holds only the schema Infrahub defines, as on an empty instance.

    The returned schema has a schema cache of its own, so loading into it never changes another schema.
    """
    baseline = SchemaBranch(cache={}, name=name)
    for definitions in CORE_SCHEMA_DEFINITIONS:
        baseline.load_schema(schema=SchemaRoot(**definitions))
    baseline.process()
    return baseline


@functools.cache
def _processed_core_schema() -> SchemaBranch:
    return build_core_schema_baseline(name=CORE_SCHEMA_BASELINE_NAME)


def copy_core_schema_baseline(name: str) -> SchemaBranch:
    """Return a copy of the processed core schema, which is built once per process, that a load can change.

    Processing replaces the schema objects it changes rather than changing them in place, so the copies share the
    cached objects and only the copy's own cache and kind lists grow.
    """
    return _processed_core_schema().duplicate_with_own_cache(name=name)


def convert_deprecated_attribute_fields(attribute: Mapping[str, Any]) -> dict[str, Any]:
    """Return a copy of a dumped attribute that holds its parameters only in their current form.

    Top-level `regex`, `min_length` and `max_length` are removed when the parameters of the kind support them,
    and their value is written into `parameters` only when `parameters` does not set it already. NumberPool
    `start_range` and `end_range` become one entry of `ranges`. The given mapping and the values nested in it
    are not changed.
    """
    converted = dict(attribute)
    parameters = dict(converted.get("parameters") or {})
    parameter_fields = get_attribute_parameters_class_for_kind(converted["kind"]).model_fields

    for field_name in DEPRECATED_ATTRIBUTE_PARAMETER_FIELDS:
        if field_name not in parameter_fields or field_name not in converted:
            continue
        value = converted.pop(field_name)
        if value is not None and parameters.get(field_name) is None:
            parameters[field_name] = value

    start = parameters.pop(NUMBER_POOL_START_FIELD, None)
    end = parameters.pop(NUMBER_POOL_END_FIELD, None)
    if start is not None or end is not None:
        bounds = {"start": start, "end": end}
        parameters["ranges"] = [{key: value for key, value in bounds.items() if value is not None}]

    if parameters or converted.get("parameters"):
        converted["parameters"] = parameters
    return converted


def _database_defaults_of_empty_fields(definition: SchemaDefinition) -> dict[str, Any]:
    return {field.name: field.default_value for field in definition.attributes if field.default_to_none}


ELEMENT_DATABASE_DEFAULTS: dict[type[NodeSchemaWrite | GenericSchemaWrite], dict[str, Any]] = {
    NodeSchemaWrite: _database_defaults_of_empty_fields(node_schema),
    GenericSchemaWrite: _database_defaults_of_empty_fields(generic_schema),
}
"""Fields that processing leaves empty but the database stores with a default, with that default."""

ATTRIBUTE_DATABASE_DEFAULTS = _database_defaults_of_empty_fields(attribute_schema)
RELATIONSHIP_DATABASE_DEFAULTS = _database_defaults_of_empty_fields(relationship_schema)


def _fill_database_defaults(item: dict[str, Any], defaults: Mapping[str, Any]) -> None:
    for name, default in defaults.items():
        if item.get(name) is None:
            item[name] = copy.deepcopy(default)


def normalize_element_for_comparison(
    element: Mapping[str, Any], write_model: type[NodeSchemaWrite | GenericSchemaWrite]
) -> dict[str, Any]:
    """Return the fields of a dumped node or generic that a schema file can carry, without IDs.

    The attributes are converted to their current form first, so the deprecated and the current form of the
    same value compare equal. An empty field that the database stores with a default holds that default, so a
    schema processed in memory and the same schema read back from the database compare equal.
    """
    converted = dict(element)
    converted["attributes"] = [
        convert_deprecated_attribute_fields(attribute) for attribute in element.get("attributes", [])
    ]
    normalized = write_model.model_validate(converted).model_dump()
    normalized.pop("id", None)
    _fill_database_defaults(normalized, ELEMENT_DATABASE_DEFAULTS[write_model])
    for attribute in normalized["attributes"]:
        attribute.pop("id", None)
        _fill_database_defaults(attribute, ATTRIBUTE_DATABASE_DEFAULTS)
    for relationship in normalized["relationships"]:
        relationship.pop("id", None)
        _fill_database_defaults(relationship, RELATIONSHIP_DATABASE_DEFAULTS)
    return normalized


@dataclass(frozen=True)
class ExportedField:
    """One field of a node or generic, or of one of its attributes or relationships, in a schema file."""

    kind: str
    collection: str | None
    """`attributes` or `relationships` for a field of an attribute or relationship, `None` for one of the node."""

    element_name: str | None
    field: str
    """The name of the field, as `parameters.<name>` for an attribute parameter."""

    def describe(self) -> dict[str, str | None]:
        return {"kind": self.kind, "element": self.element_name, "field": self.field}


def _remove_instance_fields(item: dict[str, Any]) -> None:
    for field_name in INSTANCE_FIELDS:
        item.pop(field_name, None)


def _element_kind(element: Mapping[str, Any]) -> str:
    return f"{element['namespace']}{element['name']}"


def _field_values(element: Mapping[str, Any]) -> dict[str, Any]:
    """Return the fields of one dumped element, with the attribute parameters as `parameters.<name>`."""
    values = {
        name: value
        for name, value in element.items()
        if name not in ELEMENT_COLLECTIONS and name not in {PARAMETERS_FIELD, ID_FIELD}
    }
    for name, value in (element.get(PARAMETERS_FIELD) or {}).items():
        values[f"{PARAMETERS_FIELD}.{name}"] = value
    return values


def _display_order(item: Mapping[str, Any]) -> tuple[bool, int, str]:
    """Sort key that orders attributes or relationships by order weight, then by name."""
    order_weight = item.get("order_weight")
    return (order_weight is None, order_weight or 0, item["name"])


def _find_item(element: Mapping[str, Any], collection: str, name: str) -> dict[str, Any] | None:
    for item in element.get(collection, []):
        if item["name"] == name:
            return item
    return None


def _insert_relationship(element: dict[str, Any], relationship: dict[str, Any], order: list[str]) -> None:
    """Add a relationship to a dumped element, in the position its name has in `order`."""
    relationships = element.setdefault(RELATIONSHIPS_FIELD, [])
    relationships.append(relationship)
    relationships.sort(key=lambda item: order.index(item["name"]))


def _removable_fields(model: BaseModel, element: Mapping[str, Any], kept: Iterable[str]) -> set[str]:
    """Return the optional fields of a dumped element that a schema export may leave out.

    A field in `kept` or marked to stay in an export is left out only when it holds its default value, which a
    load sets again.
    """
    model_fields = type(model).model_fields
    always_kept = KEEP_IN_EXPORT_FIELDS.get(type(model).__name__, frozenset()) | set(kept)
    return {
        name
        for name, value in element.items()
        if not model_fields[name].is_required()
        and (name not in always_kept or value == model_fields[name].get_default(call_default_factory=True))
    }


def _remove_optional_fields(model: BaseModel, element: dict[str, Any], kept: Iterable[str]) -> None:
    for name in _removable_fields(model=model, element=element, kept=kept):
        del element[name]


def _remove_optional_attribute_fields(model: AttributeSchemaWrite, attribute: dict[str, Any]) -> None:
    _remove_optional_fields(model=model, element=attribute, kept={PARAMETERS_FIELD})
    parameters = attribute.get(PARAMETERS_FIELD)
    parameters_model = model.parameters
    if parameters is None or parameters_model is None:
        return
    _remove_optional_fields(model=parameters_model, element=parameters, kept=())
    if not parameters:
        del attribute[PARAMETERS_FIELD]


class SchemaExporter:
    """Builds a schema file from a branch schema without changing that schema."""

    def __init__(self, baseline_factory: Callable[[str], SchemaBranch]) -> None:
        self._baseline_factory = baseline_factory

    def export(
        self, schema_branch: SchemaBranch, mode: SchemaExportMode, namespaces: list[str] | None
    ) -> SchemaExportDocument:
        """Return the user-defined nodes and generics of `schema_branch`, never changing `schema_branch`.

        With `namespaces`, the document holds only the nodes and generics of those namespaces, each with the values
        it has in an export without the filter.

        Raises:
            SchemaNamespaceNotFoundError: When a namespace in `namespaces` does not exist on the branch, or is a
                restricted namespace.

        """
        if namespaces:
            self._check_namespaces(schema_branch=schema_branch, namespaces=namespaces)
        started = time.monotonic()
        full_document, generated_relationships = self._build_full_document(schema_branch=schema_branch)
        if mode == SchemaExportMode.BRIEF:
            document, passes = self._reduce(
                schema_branch=schema_branch,
                full_document=full_document,
                generated_relationships=generated_relationships,
            )
        else:
            document, passes = self._add_changed_generated_relationships(
                schema_branch=schema_branch,
                full_document=full_document,
                generated_relationships=generated_relationships,
            )
        if namespaces:
            document = self._select_namespaces(document=document, namespaces=namespaces)

        log.debug(
            "Schema export built",
            branch=schema_branch.name,
            mode=mode.value,
            namespaces=namespaces,
            passes=passes,
            duration_seconds=round(time.monotonic() - started, 3),
        )
        return document

    @staticmethod
    def _check_namespaces(schema_branch: SchemaBranch, namespaces: Iterable[str]) -> None:
        """Raise one error that names every namespace of `namespaces` an export cannot select.

        Raises:
            SchemaNamespaceNotFoundError: When a namespace does not exist on the branch, or is a restricted namespace.

        """
        existing = {namespace.name for namespace in schema_branch.get_namespaces(include_internal=True)}
        namespace_messages: dict[str, str] = {}
        for namespace in dict.fromkeys(namespaces):
            if namespace in RESTRICTED_NAMESPACES:
                namespace_messages[namespace] = (
                    f"The namespace '{namespace}' is reserved for Infrahub and cannot be exported"
                )
            elif namespace not in existing:
                namespace_messages[namespace] = (
                    f"The namespace '{namespace}' does not exist on the branch '{schema_branch.name}'"
                )
        if namespace_messages:
            raise SchemaNamespaceNotFoundError(namespace_messages=namespace_messages)

    @staticmethod
    def _select_namespaces(document: SchemaExportDocument, namespaces: Iterable[str]) -> SchemaExportDocument:
        selected = set(namespaces)
        return document.model_copy(
            update={
                "generics": [generic for generic in document.generics if generic.namespace in selected],
                "nodes": [node for node in document.nodes if node.namespace in selected],
            }
        )

    def _build_full_document(self, schema_branch: SchemaBranch) -> tuple[SchemaExportDocument, GeneratedRelationships]:
        """Return the `FULL` document without the relationships that match a generated one, and those relationships."""
        generics = [
            self._export_element(element=element, write_model=GenericSchemaWrite)
            for element in self._user_elements(schema_branch=schema_branch, kinds=schema_branch.generics)
        ]
        nodes = [
            self._export_element(element=element, write_model=NodeSchemaWrite)
            for element in self._user_elements(schema_branch=schema_branch, kinds=schema_branch.nodes)
        ]
        generated_relationships: GeneratedRelationships = {}
        for element in generics + nodes:
            generated = [item for item in element[RELATIONSHIPS_FIELD] if is_generated_relationship(item)]
            if generated:
                generated_relationships[_element_kind(element)] = generated
                element[RELATIONSHIPS_FIELD] = [
                    item for item in element[RELATIONSHIPS_FIELD] if not is_generated_relationship(item)
                ]
        document = SchemaExportDocument.model_validate(
            {
                "version": SCHEMA_FILE_FORMAT_VERSION,
                "infrahub_version": __version__,
                "generics": generics,
                "nodes": nodes,
            }
        )
        return document, generated_relationships

    @staticmethod
    def _user_elements(schema_branch: SchemaBranch, kinds: Iterable[str]) -> list[NodeSchema | GenericSchema]:
        elements: list[NodeSchema | GenericSchema] = []
        for kind in sorted(kinds):
            if kind in CORE_SCHEMA_KINDS:
                continue
            element = schema_branch.get(name=kind, duplicate=False)
            if not isinstance(element, NodeSchema | GenericSchema) or element.namespace in RESTRICTED_NAMESPACES:
                continue
            elements.append(element)
        return elements

    @staticmethod
    def _export_element(
        element: NodeSchema | GenericSchema, write_model: type[NodeSchemaWrite | GenericSchemaWrite]
    ) -> dict[str, Any]:
        """Return the write-visible values of a stored node or generic, read from a dump so the element never changes.

        Attributes and relationships are written in display order, because the order a schema read back from the
        database holds them in can change between reads.
        """
        is_node = isinstance(element, NodeSchema)
        dump = element.model_dump()
        dump[ATTRIBUTES_FIELD] = sorted(
            (
                convert_deprecated_attribute_fields(attribute)
                for attribute in dump[ATTRIBUTES_FIELD]
                if not (is_node and attribute["inherited"])
            ),
            key=_display_order,
        )
        dump[RELATIONSHIPS_FIELD] = sorted(
            (relationship for relationship in dump[RELATIONSHIPS_FIELD] if not (is_node and relationship["inherited"])),
            key=_display_order,
        )
        dump[CONTAINERS_FIELD] = [
            container for container in dump[CONTAINERS_FIELD] if not (is_node and container["inherited"])
        ]
        exported = write_model.model_validate(dump).model_dump(exclude_none=True)
        _remove_instance_fields(exported)
        for collection in ELEMENT_COLLECTIONS:
            for item in exported[collection]:
                _remove_instance_fields(item)
        for attribute in exported[ATTRIBUTES_FIELD]:
            for choice in attribute.get(CHOICES_FIELD) or []:
                _remove_instance_fields(choice)
        for container in exported[CONTAINERS_FIELD]:
            _remove_instance_fields(container)
        return exported

    def _add_changed_generated_relationships(
        self,
        schema_branch: SchemaBranch,
        full_document: SchemaExportDocument,
        generated_relationships: GeneratedRelationships,
    ) -> tuple[SchemaExportDocument, int]:
        """Return the `FULL` document with each generated relationship that processing does not give again as stored.

        Also returns the number of passes, which is 0 when no stored element holds a generated relationship.
        """
        if not generated_relationships:
            return full_document, 0
        full_data = full_document.model_dump(exclude_unset=True)
        full_elements = {_element_kind(element): element for element in full_data["nodes"] + full_data["generics"]}
        stored_elements = {kind: self._normalize(schema_branch=schema_branch, kind=kind) for kind in full_elements}

        passes = 0
        while True:
            passes += 1
            baseline = self._baseline_factory(schema_branch.name)
            try:
                self._load_candidate(baseline=baseline, candidate=full_data)
            except CANDIDATE_LOAD_ERRORS as exc:
                log.warning(
                    "A schema export could not compare the generated relationships, the export leaves them out",
                    branch=schema_branch.name,
                    error=str(exc),
                )
                return full_document, passes

            changed = self._changed_generated_relationships(
                generated_relationships=generated_relationships,
                stored_elements=stored_elements,
                processed_elements={kind: self._normalize(schema_branch=baseline, kind=kind) for kind in full_elements},
                full_elements=full_elements,
            )
            if not changed:
                return SchemaExportDocument.model_validate(full_data), passes
            for kind, relationship in changed:
                self._add_relationship(
                    kind=kind, relationship=relationship, full_elements=full_elements, generated=generated_relationships
                )

    @staticmethod
    def _changed_generated_relationships(
        generated_relationships: GeneratedRelationships,
        stored_elements: Mapping[str, Mapping[str, Any]],
        processed_elements: Mapping[str, Mapping[str, Any]],
        full_elements: Mapping[str, Mapping[str, Any]],
    ) -> list[tuple[str, dict[str, Any]]]:
        """Return each generated relationship, not yet in the export, whose processed value differs from the stored one.

        A relationship whose order weight alone differs is returned only when no other relationship differs, because
        processing gives a generated relationship the order weight that follows the relationships the export holds.
        """
        changed: list[tuple[str, dict[str, Any]]] = []
        reordered: list[tuple[str, dict[str, Any]]] = []
        for kind, relationships in generated_relationships.items():
            for relationship in relationships:
                name = relationship["name"]
                if _find_item(full_elements[kind], RELATIONSHIPS_FIELD, name) is not None:
                    continue
                stored = _field_values(_find_item(stored_elements[kind], RELATIONSHIPS_FIELD, name) or {})
                processed = _field_values(_find_item(processed_elements[kind], RELATIONSHIPS_FIELD, name) or {})
                if stored == processed:
                    continue
                stored.pop(ORDER_WEIGHT_FIELD, None)
                processed.pop(ORDER_WEIGHT_FIELD, None)
                if stored == processed:
                    reordered.append((kind, relationship))
                else:
                    changed.append((kind, relationship))
        return changed or reordered

    @staticmethod
    def _add_relationship(
        kind: str,
        relationship: Mapping[str, Any],
        full_elements: Mapping[str, dict[str, Any]],
        generated: GeneratedRelationships,
    ) -> None:
        """Add a generated relationship to the `FULL` element, in display order among its other relationships."""
        full_element = full_elements[kind]
        order = [
            item["name"]
            for item in sorted(
                [*full_element.get(RELATIONSHIPS_FIELD, []), *generated[kind]],
                key=_display_order,
            )
        ]
        _insert_relationship(element=full_element, relationship=copy.deepcopy(dict(relationship)), order=order)

    def _reduce(
        self,
        schema_branch: SchemaBranch,
        full_document: SchemaExportDocument,
        generated_relationships: GeneratedRelationships,
    ) -> tuple[SchemaExportDocument, int]:
        """Return the document that leaves out every value processing produces again, and the number of passes."""
        if not full_document.nodes and not full_document.generics:
            return full_document, 0
        full_data = full_document.model_dump(exclude_unset=True)
        candidate = copy.deepcopy(full_data)
        for model, element in zip(full_document.nodes, candidate["nodes"], strict=True):
            pinned = self._pinned_properties(schema_branch=schema_branch, kind=model.kind)
            self._remove_optional_element_fields(model=model, element=element, pinned=pinned)
        for model, element in zip(full_document.generics, candidate["generics"], strict=True):
            self._remove_optional_element_fields(model=model, element=element, pinned=set())

        full_elements = {_element_kind(element): element for element in full_data["nodes"] + full_data["generics"]}
        candidate_elements = {_element_kind(element): element for element in candidate["nodes"] + candidate["generics"]}
        stored_elements = {
            kind: self._normalize(schema_branch=schema_branch, kind=kind) for kind in sorted(full_elements)
        }

        passes = 0
        while True:
            passes += 1
            baseline = self._baseline_factory(schema_branch.name)
            try:
                self._load_candidate(baseline=baseline, candidate=candidate)
            except CANDIDATE_LOAD_ERRORS as exc:
                log.warning(
                    "A schema export candidate failed validation, the export holds every value instead",
                    branch=schema_branch.name,
                    error=str(exc),
                )
                fallback, full_passes = self._add_changed_generated_relationships(
                    schema_branch=schema_branch,
                    full_document=full_document,
                    generated_relationships=generated_relationships,
                )
                return self._without_full_mode_only_fields(
                    fallback.model_dump(exclude_unset=True)
                ), passes + full_passes

            processed_elements = {kind: self._normalize(schema_branch=baseline, kind=kind) for kind in full_elements}
            differences = self._find_differences(
                stored_elements=stored_elements, processed_elements=processed_elements, full_elements=full_elements
            )
            restored = [
                difference
                for difference in differences
                if self._put_back(
                    difference=difference, candidate_elements=candidate_elements, full_elements=full_elements
                )
            ]
            for difference in restored:
                log.debug(
                    "Schema export put back a value that processing changes",
                    branch=schema_branch.name,
                    **difference.describe(),
                )
            if restored:
                continue
            # A generated relationship takes values such as its order weight from the other fields, so it is
            # compared only once a pass puts back no other field.
            changed_relationships = self._changed_generated_relationships(
                generated_relationships=generated_relationships,
                stored_elements=stored_elements,
                processed_elements=processed_elements,
                full_elements=full_elements,
            )
            for kind, relationship in changed_relationships:
                self._put_back_relationship(
                    kind=kind,
                    relationship=relationship,
                    candidate_elements=candidate_elements,
                    full_elements=full_elements,
                    generated=generated_relationships,
                )
                log.debug(
                    "Schema export put back a generated relationship that processing gives other values",
                    branch=schema_branch.name,
                    kind=kind,
                    relationship=relationship["name"],
                )
            if not changed_relationships:
                break

        if differences:
            log.warning(
                "The schema export loads to values that differ from the stored schema",
                branch=schema_branch.name,
                differences=[difference.describe() for difference in differences],
            )
        return SchemaExportDocument.model_validate(candidate), passes

    @staticmethod
    def _without_full_mode_only_fields(full_data: Mapping[str, Any]) -> SchemaExportDocument:
        """Return a `FULL` document as a `BRIEF` export that writes every value it is allowed to write."""
        data = copy.deepcopy(dict(full_data))
        for element in data["nodes"] + data["generics"]:
            for field_name in FULL_MODE_ONLY_FIELDS:
                element.pop(field_name, None)
        return SchemaExportDocument.model_validate(data)

    @staticmethod
    def _pinned_properties(schema_branch: SchemaBranch, kind: str) -> set[str]:
        """Return the properties a node holds with the value of the first generic in `inherit_from` that sets it."""
        node = schema_branch.get_node(name=kind, duplicate=False)
        node_values = node.model_dump(include=set(PROPERTIES_INHERITED_FROM_GENERIC))
        generic_values = [
            schema_branch.get_generic(name=generic_kind, duplicate=False).model_dump(
                include=set(PROPERTIES_INHERITED_FROM_GENERIC)
            )
            for generic_kind in node.inherit_from
        ]
        pinned: set[str] = set()
        for property_name in PROPERTIES_INHERITED_FROM_GENERIC:
            inherited_value = next((values[property_name] for values in generic_values if values[property_name]), None)
            if inherited_value and node_values[property_name] == inherited_value:
                pinned.add(property_name)
        return pinned

    @staticmethod
    def _remove_optional_element_fields(
        model: NodeSchemaWrite | GenericSchemaWrite, element: dict[str, Any], pinned: set[str]
    ) -> None:
        _remove_optional_fields(model=model, element=element, kept={*ELEMENT_COLLECTIONS, *pinned})
        for field_name in FULL_MODE_ONLY_FIELDS:
            element.pop(field_name, None)
        for attribute_model, attribute in zip(model.attributes, element.get(ATTRIBUTES_FIELD, []), strict=True):
            _remove_optional_attribute_fields(model=attribute_model, attribute=attribute)
        for relationship_model, relationship in zip(
            model.relationships, element.get(RELATIONSHIPS_FIELD, []), strict=True
        ):
            _remove_optional_fields(model=relationship_model, element=relationship, kept=())

    @staticmethod
    def _load_candidate(baseline: SchemaBranch, candidate: Mapping[str, Any]) -> None:
        """Load and process the candidate as a schema load does.

        Raises:
            ValueError: When the candidate does not pass the schema validation.
            ValidationError: When a kind of the candidate conflicts with a kind of the baseline.
            SchemaNotFoundError: When a path of the candidate names a kind that neither the candidate nor the
                baseline holds.
            AttributePathParsingError: When a human-friendly ID or uniqueness constraint path of the candidate
                cannot be parsed after validation.

        """
        schema = SchemaRoot(
            version=candidate["version"],
            nodes=copy.deepcopy(candidate["nodes"]),
            generics=copy.deepcopy(candidate["generics"]),
        )
        baseline.load_schema(schema=schema)
        baseline.process()

    @staticmethod
    def _normalize(schema_branch: SchemaBranch, kind: str) -> dict[str, Any]:
        element = schema_branch.get(name=kind, duplicate=False)
        write_model = NodeSchemaWrite if isinstance(element, NodeSchema) else GenericSchemaWrite
        return normalize_element_for_comparison(element.model_dump(), write_model=write_model)

    def _find_differences(
        self,
        stored_elements: Mapping[str, Mapping[str, Any]],
        processed_elements: Mapping[str, Mapping[str, Any]],
        full_elements: Mapping[str, Mapping[str, Any]],
    ) -> list[ExportedField]:
        """Return each write-visible field of an exported element whose processed value differs from the stored one."""
        differences: list[ExportedField] = []
        for kind, full_element in full_elements.items():
            stored = stored_elements[kind]
            processed_element = processed_elements[kind]
            differences.extend(
                ExportedField(kind=kind, collection=None, element_name=None, field=field)
                for field in self._differing_fields(stored=stored, processed=processed_element)
                if field not in FULL_MODE_ONLY_FIELDS
            )
            for collection in ELEMENT_COLLECTIONS:
                for item in full_element[collection]:
                    name = item["name"]
                    differences.extend(
                        ExportedField(kind=kind, collection=collection, element_name=name, field=field)
                        for field in self._differing_fields(
                            stored=_find_item(stored, collection, name) or {},
                            processed=_find_item(processed_element, collection, name) or {},
                        )
                    )
        return differences

    @staticmethod
    def _differing_fields(stored: Mapping[str, Any], processed: Mapping[str, Any]) -> list[str]:
        stored_values = _field_values(stored)
        processed_values = _field_values(processed)
        return [
            field
            for field in sorted(stored_values.keys() | processed_values.keys())
            if stored_values.get(field) != processed_values.get(field)
        ]

    @classmethod
    def _put_back_relationship(
        cls,
        kind: str,
        relationship: Mapping[str, Any],
        candidate_elements: Mapping[str, dict[str, Any]],
        full_elements: Mapping[str, dict[str, Any]],
        generated: GeneratedRelationships,
    ) -> None:
        """Add a generated relationship to the `FULL` element, and to the candidate without its optional fields.

        The next pass puts back each optional field whose processed value still differs.
        """
        cls._add_relationship(kind=kind, relationship=relationship, full_elements=full_elements, generated=generated)
        candidate_relationship = copy.deepcopy(dict(relationship))
        _remove_optional_fields(
            model=RelationshipSchemaWrite.model_validate(relationship),
            element=candidate_relationship,
            kept=GENERATED_RELATIONSHIP_KEPT_FIELDS,
        )
        order = [item["name"] for item in full_elements[kind][RELATIONSHIPS_FIELD]]
        _insert_relationship(element=candidate_elements[kind], relationship=candidate_relationship, order=order)

    @staticmethod
    def _put_back(
        difference: ExportedField,
        candidate_elements: Mapping[str, dict[str, Any]],
        full_elements: Mapping[str, Mapping[str, Any]],
    ) -> bool:
        """Copy a field from the `FULL` document into the candidate, and return whether the candidate lacked it."""
        candidate_item: dict[str, Any] | None = candidate_elements[difference.kind]
        full_item: Mapping[str, Any] | None = full_elements[difference.kind]
        if difference.collection is not None and difference.element_name is not None:
            candidate_item = _find_item(
                candidate_elements[difference.kind], difference.collection, difference.element_name
            )
            full_item = _find_item(full_elements[difference.kind], difference.collection, difference.element_name)
        if candidate_item is None or full_item is None:
            return False

        full_values = _field_values(full_item)
        if difference.field not in full_values or difference.field in _field_values(candidate_item):
            return False

        value = copy.deepcopy(full_values[difference.field])
        parameters_prefix = f"{PARAMETERS_FIELD}."
        if difference.field.startswith(parameters_prefix):
            candidate_item.setdefault(PARAMETERS_FIELD, {})[difference.field.removeprefix(parameters_prefix)] = value
        else:
            candidate_item[difference.field] = value
        return True
