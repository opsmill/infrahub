from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol, assert_never

from pydantic import BaseModel, TypeAdapter

from infrahub.core.constants import HashableModelState
from infrahub.core.constants.schema import SCHEMA_ELEMENT_NAME_PROPERTY
from infrahub.core.schema import GenericSchema, NodeSchema, RelationshipSchema
from infrahub.core.schema.attribute_schema import get_attribute_schema_class_for_kind
from infrahub.core.schema_change.enums import SchemaOperationNodeType, SchemaOperationSection, SchemaOperationType
from infrahub.core.schema_change.field_name_changes import FieldNameChanges
from infrahub.core.schema_change.operations import read_kind_name
from infrahub.core.schema_change.schema_elements import find_element, split_property_path
from infrahub.exceptions import SchemaOperationTargetExistsError, SchemaOperationTargetNotFoundError

if TYPE_CHECKING:
    from collections.abc import Sequence

    from pydantic import JsonValue

    from infrahub.core.schema import AttributeSchema, MainSchemaTypes
    from infrahub.core.schema.derivation import SchemaDerivation
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.operations import SchemaOperation

ATTRIBUTE_KIND_KEY = "kind"


class SchemaProcessor(Protocol):
    """Processes a schema in place and returns the derivation records of the run."""

    def process(self, *, schema: SchemaBranch, default_branch_schema: SchemaBranch) -> list[SchemaDerivation]: ...


@dataclass(frozen=True)
class AppliedSchema:
    """A processed copy of a schema with schema operations applied, and the values derived while building it."""

    schema: SchemaBranch
    rewrite_derivations: list[SchemaDerivation]
    """The records of the rewrite of path properties to the names after the operations, made before processing."""

    processing_derivations: list[SchemaDerivation]

    @property
    def derivations(self) -> list[SchemaDerivation]:
        """The records of the rewrite of path properties, then those of processing."""
        return [*self.rewrite_derivations, *self.processing_derivations]


@dataclass
class PartialSchemaApplication:
    """A copy of a schema that operations are applied to one at a time, which is not processed yet.

    Applying an operation changes `schema` and `field_name_changes` in place.
    """

    schema: SchemaBranch
    field_name_changes: dict[str, FieldNameChanges]
    """What the operations applied so far renamed, removed or set, by the kind as it is named now."""


class SchemaChangeApplier:
    """Applies schema operations to a copy of a schema and processes the result."""

    def __init__(self, processor: SchemaProcessor) -> None:
        self.processor = processor

    def apply(
        self,
        *,
        target_schema: SchemaBranch,
        operations: Sequence[SchemaOperation],
        default_branch_schema: SchemaBranch,
    ) -> AppliedSchema:
        """Return a processed copy of `target_schema` with the operations applied in order; `target_schema` is unchanged.

        Raises:
            SchemaOperationTargetNotFoundError: When an operation names a kind, attribute or relationship that the
                schema does not have at that step.
            SchemaOperationTargetExistsError: When an operation adds a kind, or an attribute or relationship of a
                kind, or renames a kind to one that the schema already has at that step, or when a rename leaves two
                attributes or relationships of a kind with the same name after the last operation.

        """
        application = self.start(target_schema=target_schema)
        for position, operation in enumerate(operations):
            self.apply_operation(application=application, position=position, operation=operation)
        return self.finish(application=application, default_branch_schema=default_branch_schema)

    def start(self, *, target_schema: SchemaBranch) -> PartialSchemaApplication:
        """Return a copy of `target_schema` with no operation applied; `target_schema` is unchanged."""
        return PartialSchemaApplication(schema=target_schema.duplicate(), field_name_changes={})

    def apply_operation(
        self, *, application: PartialSchemaApplication, position: int, operation: SchemaOperation
    ) -> None:
        """Apply one operation to the schema of `application`, which stays as it was when the operation is refused.

        Raises:
            SchemaOperationTargetNotFoundError: When the operation names a kind, attribute or relationship that the
                schema does not have.
            SchemaOperationTargetExistsError: When the operation adds a kind, or an attribute or relationship of a
                kind, or renames a kind to one that the schema already has.

        """
        self._apply_operation(
            schema=application.schema,
            position=position,
            operation=operation,
            field_name_changes=application.field_name_changes,
        )

    def get_target(
        self, *, application: PartialSchemaApplication, position: int, operation: SchemaOperation
    ) -> NodeSchema | GenericSchema | AttributeSchema | RelationshipSchema:
        """Return what the operation would change: the attribute or relationship that it names, or else its kind.

        Raises:
            SchemaOperationTargetNotFoundError: When the schema of `application` does not have it.

        """
        node = self._get_kind(schema=application.schema, position=position, operation=operation)
        if operation.section is None or operation.element_name is None:
            return node
        return self._get_element(
            node=node,
            position=position,
            operation=operation,
            changes=application.field_name_changes.get(operation.kind),
        )

    def finish(self, *, application: PartialSchemaApplication, default_branch_schema: SchemaBranch) -> AppliedSchema:
        """Process the schema of `application` after its last operation, and return it.

        Raises:
            SchemaOperationTargetExistsError: When a rename leaves two attributes or relationships of a kind with
                the same name.
            ValueError: When the schema that the operations produce is not valid.
            ValidationError: When the schema that the operations produce breaks a rule that is checked with this
                error, for example a number pool attribute that is optional.
            SchemaNotFoundError: When the schema that the operations produce names a kind that it does not have.

        """
        rewrite_derivations = self._rewrite_path_properties(
            schema=application.schema, field_name_changes=application.field_name_changes
        )
        processing_derivations = self.processor.process(
            schema=application.schema, default_branch_schema=default_branch_schema
        )
        return AppliedSchema(
            schema=application.schema,
            rewrite_derivations=rewrite_derivations,
            processing_derivations=processing_derivations,
        )

    def _rewrite_path_properties(
        self, schema: SchemaBranch, field_name_changes: dict[str, FieldNameChanges]
    ) -> list[SchemaDerivation]:
        derivations: list[SchemaDerivation] = []
        for kind, changes in field_name_changes.items():
            if not schema.has(name=kind):
                continue
            node = schema.get(name=kind)
            self._refuse_a_rename_onto_a_kept_name(node=node, changes=changes)
            derivations.extend(changes.rewrite_paths(node=node))
            schema.set(name=kind, schema=node)
        return derivations

    def _apply_operation(
        self,
        schema: SchemaBranch,
        position: int,
        operation: SchemaOperation,
        field_name_changes: dict[str, FieldNameChanges],
    ) -> None:
        match operation.operation_type:
            case SchemaOperationType.NODE_ADD:
                added_node = self._build_node(operation=operation)
                if added_node.kind in schema.nodes or added_node.kind in schema.generics:
                    raise SchemaOperationTargetExistsError(
                        position=position, operation_type=operation.operation_type, kind=added_node.kind
                    )
                schema.set(name=added_node.kind, schema=added_node)
            case SchemaOperationType.NODE_REMOVE:
                node = self._get_kind(schema=schema, position=position, operation=operation)
                node.state = HashableModelState.ABSENT
                schema.set(name=operation.kind, schema=node)
            case SchemaOperationType.NODE_PROPERTY:
                node = self._get_kind(schema=schema, position=position, operation=operation)
                property_name = self._property_name(operation=operation)
                self._set_property(holder=node, property_name=property_name, value=operation.value)
                field_name_changes.setdefault(operation.kind, FieldNameChanges()).set_property(property_name)
                schema.set(name=operation.kind, schema=node)
            case SchemaOperationType.NODE_RENAME:
                self._rename_kind(
                    schema=schema, position=position, operation=operation, field_name_changes=field_name_changes
                )
            case SchemaOperationType.ELEMENT_ADD:
                node = self._get_kind(schema=schema, position=position, operation=operation)
                self._add_element(node=node, position=position, operation=operation)
                schema.set(name=operation.kind, schema=node)
            case SchemaOperationType.ELEMENT_REMOVE:
                node = self._get_kind(schema=schema, position=position, operation=operation)
                element = self._get_element(
                    node=node, position=position, operation=operation, changes=field_name_changes.get(operation.kind)
                )
                section = self._section(operation=operation)
                if section == SchemaOperationSection.ATTRIBUTES:
                    node.attributes = [item for item in node.attributes if item is not element]
                else:
                    node.relationships = [item for item in node.relationships if item is not element]
                field_name_changes.setdefault(operation.kind, FieldNameChanges()).remove(
                    element=element, section=section
                )
                schema.set(name=operation.kind, schema=node)
            case SchemaOperationType.ELEMENT_PROPERTY:
                node = self._get_kind(schema=schema, position=position, operation=operation)
                element = self._get_element(
                    node=node, position=position, operation=operation, changes=field_name_changes.get(operation.kind)
                )
                property_name = self._property_name(operation=operation)
                name_before = element.name
                self._set_property(holder=element, property_name=property_name, value=operation.value)
                if property_name == SCHEMA_ELEMENT_NAME_PROPERTY and element.name != name_before:
                    field_name_changes.setdefault(operation.kind, FieldNameChanges()).rename(
                        element=element,
                        section=self._section(operation=operation),
                        old_name=name_before,
                        position=position,
                    )
                schema.set(name=operation.kind, schema=node)
            case _ as unreachable:
                assert_never(unreachable)

    def _rename_kind(
        self,
        schema: SchemaBranch,
        position: int,
        operation: SchemaOperation,
        field_name_changes: dict[str, FieldNameChanges],
    ) -> None:
        node = self._get_kind(schema=schema, position=position, operation=operation)
        kind_name = read_kind_name(operation.value)
        if kind_name is None:
            raise ValueError(f"Operation {operation.operation_type.value} requires a name and a namespace")
        if kind_name.kind != operation.kind and (kind_name.kind in schema.nodes or kind_name.kind in schema.generics):
            raise SchemaOperationTargetExistsError(
                position=position, operation_type=operation.operation_type, kind=kind_name.kind
            )
        node.name = kind_name.name
        node.namespace = kind_name.namespace
        schema.delete(name=operation.kind)
        if operation.kind in field_name_changes:
            field_name_changes[node.kind] = field_name_changes.pop(operation.kind)
        schema.set(name=node.kind, schema=node)

    def _build_node(self, operation: SchemaOperation) -> NodeSchema | GenericSchema:
        if operation.node_type == SchemaOperationNodeType.GENERIC:
            return GenericSchema.model_validate(operation.value)
        return NodeSchema.model_validate(operation.value)

    def _add_element(self, node: NodeSchema | GenericSchema, position: int, operation: SchemaOperation) -> None:
        definition = operation.value
        if not isinstance(definition, dict):
            raise ValueError(f"Operation {operation.operation_type.value} requires a definition as its value")
        section = self._section(operation=operation)
        element_name = self._element_name(operation=operation)
        if find_element(node=node, section=section, name=element_name) is not None:
            raise SchemaOperationTargetExistsError(
                position=position,
                operation_type=operation.operation_type,
                kind=operation.kind,
                section=section,
                element_name=element_name,
            )
        match section:
            case SchemaOperationSection.ATTRIBUTES:
                attribute_kind = definition.get(ATTRIBUTE_KIND_KEY)
                if not isinstance(attribute_kind, str):
                    raise ValueError(
                        f"The attribute definition of operation {operation.operation_type.value} has no kind"
                    )
                attribute_class = get_attribute_schema_class_for_kind(kind=attribute_kind)
                node.attributes.append(attribute_class.model_validate(definition))
            case SchemaOperationSection.RELATIONSHIPS:
                node.relationships.append(RelationshipSchema.model_validate(definition))

    def _get_kind(self, schema: SchemaBranch, position: int, operation: SchemaOperation) -> NodeSchema | GenericSchema:
        if operation.kind not in schema.nodes and operation.kind not in schema.generics:
            raise SchemaOperationTargetNotFoundError(
                position=position, operation_type=operation.operation_type, kind=operation.kind
            )
        return schema.get_node_or_generic_schema(name=operation.kind)

    def _get_element(
        self,
        node: NodeSchema | GenericSchema,
        position: int,
        operation: SchemaOperation,
        changes: FieldNameChanges | None,
    ) -> AttributeSchema | RelationshipSchema:
        """Return the element that the operation names, preferring one that no earlier operation renamed.

        A rename can give an element the name of another element that a later rename moves away, so the two share
        that name until the later rename.

        Raises:
            SchemaOperationTargetNotFoundError: When the kind has no element with that name in that section.

        """
        section = self._section(operation=operation)
        element_name = self._element_name(operation=operation)
        elements: Sequence[AttributeSchema | RelationshipSchema] = (
            node.attributes if section == SchemaOperationSection.ATTRIBUTES else node.relationships
        )
        named = [item for item in elements if item.name == element_name]
        kept = [item for item in named if changes is None or not changes.was_renamed(item)]
        element = next(iter(kept or named), None)
        if element is None:
            raise SchemaOperationTargetNotFoundError(
                position=position,
                operation_type=operation.operation_type,
                kind=operation.kind,
                section=section,
                element_name=element_name,
            )
        return element

    def _refuse_a_rename_onto_a_kept_name(self, node: MainSchemaTypes, changes: FieldNameChanges) -> None:
        for section in SchemaOperationSection:
            elements: Sequence[AttributeSchema | RelationshipSchema] = (
                node.attributes if section == SchemaOperationSection.ATTRIBUTES else node.relationships
            )
            names = [element.name for element in elements]
            for element in elements:
                if element.id is None or element.id not in changes.rename_positions or names.count(element.name) < 2:
                    continue
                raise SchemaOperationTargetExistsError(
                    position=changes.rename_positions[element.id],
                    operation_type=SchemaOperationType.ELEMENT_PROPERTY,
                    kind=node.kind,
                    section=section,
                    element_name=element.name,
                )

    def _section(self, operation: SchemaOperation) -> SchemaOperationSection:
        if operation.section is None:
            raise ValueError(f"Operation {operation.operation_type.value} requires 'section'")
        return operation.section

    def _element_name(self, operation: SchemaOperation) -> str:
        if operation.element_name is None:
            raise ValueError(f"Operation {operation.operation_type.value} requires 'element_name'")
        return operation.element_name

    def _property_name(self, operation: SchemaOperation) -> str:
        if operation.property_name is None:
            raise ValueError(f"Operation {operation.operation_type.value} requires 'property_name'")
        return operation.property_name

    def _set_property(self, holder: BaseModel, property_name: str, value: JsonValue) -> None:
        """Set a dotted property path to a JSON value, converted to the type of the field it lands in.

        Raises:
            ValueError: When a level of the path is not a model.

        """
        *parents, field_name = split_property_path(property_name)
        target: object = holder
        for parent in parents:
            target = getattr(target, parent)
        if not isinstance(target, BaseModel) or field_name not in type(target).model_fields:
            raise ValueError(f"Unable to set the property {property_name!r} of {type(holder).__name__}")
        annotation = type(target).model_fields[field_name].annotation
        setattr(target, field_name, TypeAdapter(annotation).validate_python(value))
