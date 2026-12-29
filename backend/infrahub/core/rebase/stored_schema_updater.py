from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from typing import TYPE_CHECKING

from infrahub.core.constants import HashableModelState
from infrahub.core.constants.schema import SCHEMA_KIND_NAME_PROPERTIES
from infrahub.core.models import HashableModel
from infrahub.core.schema.manager import SchemaManager
from infrahub.core.schema_change.enums import SchemaOperationSection, SchemaOperationType
from infrahub.core.schema_change.operations import INSTANCE_ID_KEY, NUMBER_POOL_ID_KEY
from infrahub.core.schema_change.schema_elements import (
    find_element,
    find_element_by_id,
    section_elements,
    split_property_path,
)

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable

    from infrahub.core.models import HashableModelDiff, SchemaDiff
    from infrahub.core.schema import AttributeSchema, GenericSchema, NodeSchema, RelationshipSchema
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.operations import SchemaOperation
    from infrahub.core.schema_change.replay.planner import PlannedStep

ID_FIELDS = frozenset({INSTANCE_ID_KEY, NUMBER_POOL_ID_KEY})
"""The fields that name a stored node, which a planned schema does not hold for what the branch added."""

SECTION_FIELDS = frozenset(section.value for section in SchemaOperationSection)
KIND_OPERATIONS = frozenset({SchemaOperationType.NODE_ADD, SchemaOperationType.NODE_REMOVE})
ELEMENT_OPERATIONS = frozenset({SchemaOperationType.ELEMENT_ADD, SchemaOperationType.ELEMENT_REMOVE})


@dataclass(frozen=True)
class ChangedElement:
    """An attribute or a relationship that a step changes."""

    section: SchemaOperationSection
    name: str
    element_id: str | None
    property_names: frozenset[str] | None
    """The properties that the step changes; `None` for every property."""


@dataclass(frozen=True)
class ChangedKind:
    """A kind that a step changes, itself or in its attributes and its relationships."""

    name: str
    kind_id: str | None
    property_names: frozenset[str] | None
    """The properties that the step changes; `None` for every property and every element."""

    elements: tuple[ChangedElement, ...]


class StoredSchemaUpdater:
    """Gives the stored schema of a rebased branch the planned value of everything that a step changes, and changes nothing else."""

    def update(self, *, stored_schema: SchemaBranch, step: PlannedStep) -> SchemaBranch:
        """Return a copy of the stored schema that differs from it only where the plan holds another value.

        The stored schema holds the result of every schema change of the branch, so the planned value is the one after
        the last step. Each kind, attribute and relationship of the stored schema keeps its ID, and a kind to delete
        has the state `absent`.

        Args:
            stored_schema: The schema of the branch with its stored values only.

        Raises:
            ValueError: When a step of the plan is refused.

        """
        if step.origin_schema is None or step.candidate is None or step.last_schema is None:
            schema_change = step.schema_change
            raise ValueError(
                f"The step of the schema change {schema_change.summary} (version {schema_change.version}) belongs to a "
                "plan with a refused step"
            )
        updated_schema = stored_schema.duplicate()
        changed_kinds = [
            *self._kinds_of_difference(
                diff=step.candidate.validation.diff,
                origin_schema=step.origin_schema,
                candidate_schema=step.candidate.schema,
            ),
            *(self._kind_of_operation(operation=left_out.operation) for left_out in step.left_out),
        ]
        for changed_kind in changed_kinds:
            self._update_kind(schema=updated_schema, planned_schema=step.last_schema, changed_kind=changed_kind)
        return updated_schema

    def _kinds_of_difference(
        self, *, diff: SchemaDiff, origin_schema: SchemaBranch, candidate_schema: SchemaBranch
    ) -> list[ChangedKind]:
        whole_kinds = [
            ChangedKind(
                name=kind,
                kind_id=schema.get(name=kind, duplicate=False).id,
                property_names=None,
                elements=(),
            )
            for kinds, schema in ((diff.added, candidate_schema), (diff.removed, origin_schema))
            for kind in kinds
        ]
        changed_kinds: list[ChangedKind] = []
        for kind, kind_diff in diff.changed.items():
            node = candidate_schema.get_node_or_generic_schema(name=kind, duplicate=False)
            origin_node = self._find_kind(schema=origin_schema, name=kind, kind_id=node.id)
            changed_kinds.append(
                ChangedKind(
                    name=kind,
                    kind_id=node.id,
                    property_names=frozenset(kind_diff.changed) - SECTION_FIELDS,
                    elements=tuple(
                        element
                        for section in SchemaOperationSection
                        if (section_diff := kind_diff.changed.get(section.value)) is not None
                        for element in self._elements_of_difference(
                            diff=section_diff, section=section, origin_node=origin_node, node=node
                        )
                    ),
                )
            )
        return [*whole_kinds, *changed_kinds]

    def _elements_of_difference(
        self,
        *,
        diff: HashableModelDiff,
        section: SchemaOperationSection,
        origin_node: NodeSchema | GenericSchema | None,
        node: NodeSchema | GenericSchema,
    ) -> list[ChangedElement]:
        changed_elements: list[ChangedElement] = []
        for names, holder in ((diff.added, node), (diff.removed, origin_node), (diff.changed, node)):
            for name, element_diff in names.items():
                element = None if holder is None else find_element(node=holder, section=section, name=name)
                changed_elements.append(
                    ChangedElement(
                        section=section,
                        name=name,
                        element_id=None if element is None else element.id,
                        property_names=None if element_diff is None else frozenset(element_diff.changed),
                    )
                )
        return changed_elements

    def _kind_of_operation(self, *, operation: SchemaOperation) -> ChangedKind:
        """Return what an operation names, without an ID because an operation holds none."""
        property_names: frozenset[str] = frozenset()
        if operation.property_name is not None:
            property_names = frozenset(split_property_path(operation.property_name)[:1])
        if operation.section is None or operation.element_name is None:
            if operation.operation_type is SchemaOperationType.NODE_RENAME:
                property_names = frozenset(SCHEMA_KIND_NAME_PROPERTIES)
            return ChangedKind(
                name=operation.kind,
                kind_id=None,
                property_names=None if operation.operation_type in KIND_OPERATIONS else property_names,
                elements=(),
            )
        return ChangedKind(
            name=operation.kind,
            kind_id=None,
            property_names=frozenset(),
            elements=(
                ChangedElement(
                    section=operation.section,
                    name=operation.element_name,
                    element_id=None,
                    property_names=None if operation.operation_type in ELEMENT_OPERATIONS else property_names,
                ),
            ),
        )

    def _update_kind(self, *, schema: SchemaBranch, planned_schema: SchemaBranch, changed_kind: ChangedKind) -> None:
        planned = self._find_kind(schema=planned_schema, name=changed_kind.name, kind_id=changed_kind.kind_id)
        if planned is not None and planned.state is HashableModelState.ABSENT:
            planned = None
        stored = self._find_kind(
            schema=schema,
            name=changed_kind.name if planned is None else planned.kind,
            kind_id=changed_kind.kind_id if planned is None else planned.id,
        )
        if planned is None:
            if stored is not None:
                stored.state = HashableModelState.ABSENT
                schema.set(name=stored.kind, schema=stored)
            return
        if stored is None:
            schema.set(name=planned.kind, schema=self._new_kind(planned=planned))
            return

        stored_name = stored.kind
        self._copy_properties(holder=stored, planned=planned, property_names=changed_kind.property_names)
        elements: Iterable[ChangedElement] = changed_kind.elements
        if changed_kind.property_names is None:
            elements = self._every_element(planned=planned, stored=stored)
        for element in elements:
            self._update_element(node=stored, planned_node=planned, changed_element=element)
        if stored.kind != stored_name:
            schema.delete(name=stored_name)
        schema.set(name=stored.kind, schema=stored)

    def _every_element(
        self, *, planned: NodeSchema | GenericSchema, stored: NodeSchema | GenericSchema
    ) -> list[ChangedElement]:
        return [
            ChangedElement(section=section, name=element.name, element_id=element.id, property_names=None)
            for section in SchemaOperationSection
            for node in (planned, stored)
            for element in section_elements(node=node, section=section)
        ]

    def _update_element(
        self,
        *,
        node: NodeSchema | GenericSchema,
        planned_node: NodeSchema | GenericSchema,
        changed_element: ChangedElement,
    ) -> None:
        section = changed_element.section
        planned = self._find_element(
            node=planned_node, section=section, name=changed_element.name, element_id=changed_element.element_id
        )
        if planned is not None and not self._is_stored_with_its_kind(element=planned):
            planned = None
        stored = self._find_element(
            node=node,
            section=section,
            name=changed_element.name if planned is None else planned.name,
            element_id=changed_element.element_id if planned is None else planned.id,
        )
        if planned is not None and stored is not None:
            self._copy_properties(holder=stored, planned=planned, property_names=changed_element.property_names)
            return
        elements = [item for item in section_elements(node=node, section=section) if item is not stored]
        if planned is not None:
            elements.append(self._new_element(planned=planned))
        setattr(node, section.value, elements)

    def _copy_properties(
        self, *, holder: HashableModel, planned: HashableModel, property_names: Collection[str] | None
    ) -> None:
        """Set properties of a stored value to those of the planned value, and keep every ID that the stored value holds."""
        names = type(planned).model_fields if property_names is None else property_names
        for name in names:
            if name in ID_FIELDS or name in SECTION_FIELDS:
                continue
            stored_value = getattr(holder, name)
            planned_value = getattr(planned, name)
            if isinstance(stored_value, HashableModel) and type(stored_value) is type(planned_value):
                self._copy_properties(holder=stored_value, planned=planned_value, property_names=None)
            else:
                setattr(holder, name, deepcopy(planned_value))

    def _new_kind(self, *, planned: NodeSchema | GenericSchema) -> NodeSchema | GenericSchema:
        """Return a planned kind as the save of a new kind stores it, without an ID."""
        node = planned.duplicate()
        node.id = None
        for section in SchemaOperationSection:
            setattr(
                node,
                section.value,
                [
                    self._new_element(planned=element)
                    for element in section_elements(node=planned, section=section)
                    if self._is_stored_with_its_kind(element=element)
                ],
            )
        return node

    def _new_element(self, *, planned: AttributeSchema | RelationshipSchema) -> AttributeSchema | RelationshipSchema:
        element = planned.duplicate()
        element.id = None
        return element

    def _is_stored_with_its_kind(self, *, element: AttributeSchema | RelationshipSchema) -> bool:
        """Return whether the database holds the element for its kind, and not for a generic or for no kind."""
        return not element.inherited and not SchemaManager.is_virtual_relationship(name=element.name)

    def _find_kind(self, *, schema: SchemaBranch, name: str, kind_id: str | None) -> NodeSchema | GenericSchema | None:
        """Return a copy of the kind that has the ID, or else of the kind that has the name."""
        if kind_id is not None:
            node = schema.get_node_or_generic_by_id_or_none(id=kind_id)
            if node is not None:
                return node
        return schema.get_node_or_generic_schema(name=name) if schema.has_node_or_generic(name=name) else None

    def _find_element(
        self,
        *,
        node: NodeSchema | GenericSchema,
        section: SchemaOperationSection,
        name: str,
        element_id: str | None,
    ) -> AttributeSchema | RelationshipSchema | None:
        """Return the element that has the ID, or else the element that has the name."""
        if element_id is not None:
            element = find_element_by_id(node=node, section=section, element_id=element_id)
            if element is not None:
                return element
        return find_element(node=node, section=section, name=name)
