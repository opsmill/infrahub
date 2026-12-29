from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from infrahub.core.constants import HashableModelState
from infrahub.core.constants.schema import (
    SCHEMA_KIND_PROPERTIES_NAMING_KINDS,
    SCHEMA_RELATIONSHIP_PROPERTIES_NAMING_KINDS,
    USED_BY_PROPERTY,
)
from infrahub.core.schema import GenericSchema, NodeSchema, RelationshipSchema, SchemaRoot
from infrahub.core.schema.basenode_schema import SCHEMA_PATH_PROPERTIES
from infrahub.core.schema_change.enums import SchemaOperationSection
from infrahub.core.schema_change.operation_builder import LaidOverSchema
from infrahub.core.schema_change.operations import INSTANCE_ID_KEY, KindName
from infrahub.core.schema_change.schema_elements import find_element, find_element_by_id, section_elements
from infrahub.exceptions import (
    SchemaAttributeRenameChainError,
    SchemaNameReusedError,
    SchemaNotFoundError,
    ValidationError,
)

if TYPE_CHECKING:
    from pydantic import JsonValue

    from infrahub.core.schema import AttributeSchema, MainSchemaTypes
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.operation_builder import SchemaOperationBuilder, SchemaOperationBuildResult
    from infrahub.core.schema_change.operations import SchemaOperation

    type Definition = dict[str, JsonValue]

STATE_KEY = "state"
NAME_KEY = "name"
NAMESPACE_KEY = "namespace"
CHOICES_KEY = "choices"
SECTION_KEYS = frozenset(section.value for section in SchemaOperationSection)

SCHEMA_DIFFERENCE_ERRORS = (
    SchemaAttributeRenameChainError,
    SchemaNameReusedError,
    SchemaNotFoundError,
    ValidationError,
    ValueError,
)
"""What building the difference of two schemas raises for schemas whose difference it cannot state as operations."""


@dataclass
class _Renames:
    """The kinds, attributes and relationships that hold another name in the end schema, found by their IDs."""

    kinds: dict[str, KindName] = field(default_factory=dict)
    """The name in the end schema of each renamed kind, by its kind in the start schema."""

    elements: dict[tuple[str, SchemaOperationSection], dict[str, str]] = field(default_factory=dict)
    """The new name of each renamed element that a kind defines itself, by the kind in the start schema, then by the ID of the element."""

    freed_elements: dict[tuple[str, SchemaOperationSection], set[str]] = field(default_factory=dict)
    """The ID of each element that the end schema lacks and whose name another element of the kind holds there, by the kind in the start schema."""

    @property
    def is_empty(self) -> bool:
        return not self.kinds and not self.elements and not self.freed_elements


@dataclass(frozen=True)
class _SectionRenames:
    """What the attributes or the relationships that a kind defines itself became in the end schema, found by their IDs."""

    name_changes: dict[str, tuple[str, str]]
    """The name in the start schema and the name in the end schema of each renamed element, by the ID of the element."""

    freed: set[str]
    """The ID of each element that the end schema lacks and whose name another element of the kind holds there."""


class SchemaDifferenceOperationBuilder:
    """Builds the operations that turn one processed schema into another one.

    The second schema is written as a schema file that is laid over the first one, so a kind, an attribute or a
    relationship is the same in both schemas when it has the same ID in both, and the operations hold the values
    that processing calculated beside the values that a user stated.
    """

    def __init__(self, operation_builder: SchemaOperationBuilder) -> None:
        self.operation_builder = operation_builder

    def build(self, *, start_schema: SchemaBranch, end_schema: SchemaBranch) -> list[list[SchemaOperation]]:
        """Return the operations that turn `start_schema` into `end_schema`, as one or two schema changes to apply in order.

        The first group holds the renames of kinds, attributes and relationships, with the references to a renamed
        kind and the removal of an element whose name another element of its kind takes. The second group holds every
        other operation, and names each kind and element as it is after the first group. A group that would hold no
        operation is left out, so two equal schemas give no group. Neither schema is changed.

        Raises:
            SchemaAttributeRenameChainError: When an attribute of a kind takes the name that another attribute of
                the kind had, as in a swap or a chain of renames. The attributes that the kind inherits count.
            SchemaNameReusedError: When a kind takes the name that another kind had, by a rename or by an addition.
            SchemaNotFoundError: When a schema file built from one schema names a kind that the other does not hold.
            ValueError: When a schema file built from the end schema cannot be laid over the start schema.
            ValidationError: When processing refuses a schema file laid over the start schema.

        """
        renames = self._find_renames(start_schema=start_schema, end_schema=end_schema)
        groups: list[list[SchemaOperation]] = []
        renamed_schema = start_schema
        if not renames.is_empty:
            renamed = self._build_operations(
                branch_schema=start_schema,
                schema_root=self._renames_file(start_schema=start_schema, renames=renames),
                default_branch_schema=start_schema,
            )
            groups.append(renamed.operations)
            renamed_schema = renamed.direct_load_schema

        difference_file = self._difference_file(start_schema=renamed_schema, end_schema=end_schema)
        if difference_file.nodes or difference_file.generics:
            difference = self._build_operations(
                branch_schema=renamed_schema, schema_root=difference_file, default_branch_schema=start_schema
            )
            groups.append(difference.operations)
        return [group for group in groups if group]

    def _build_operations(
        self, *, branch_schema: SchemaBranch, schema_root: SchemaRoot, default_branch_schema: SchemaBranch
    ) -> SchemaOperationBuildResult:
        """Lay `schema_root` over a copy of `branch_schema` and return its operations; the file sets no field to null."""
        return self.operation_builder.build(
            laid_over=LaidOverSchema.lay_over(branch_schema=branch_schema, schema_root=schema_root),
            default_branch_schema=default_branch_schema,
            cleared=frozenset(),
        )

    def _find_renames(self, *, start_schema: SchemaBranch, end_schema: SchemaBranch) -> _Renames:
        renames = _Renames()
        kept_kinds: list[tuple[MainSchemaTypes, MainSchemaTypes]] = []
        attribute_name_changes: dict[str, list[tuple[str, str]]] = {}
        for kind, kind_id in start_schema.get_all_kind_id_map(nodes_and_generics_only=True).items():
            if kind_id is None:
                continue
            end_node = end_schema.get_node_or_generic_by_id_or_none(id=kind_id, duplicate=False)
            if end_node is None:
                continue
            start_node = start_schema.get(name=kind, duplicate=False)
            kept_kinds.append((start_node, end_node))
            if end_node.kind != start_node.kind:
                renames.kinds[start_node.kind] = KindName(name=end_node.name, namespace=end_node.namespace)
            for section in SchemaOperationSection:
                found = self._find_element_renames(section=section, start_node=start_node, end_node=end_node)
                if found.name_changes:
                    renames.elements[start_node.kind, section] = {
                        element_id: new_name for element_id, (_, new_name) in found.name_changes.items()
                    }
                if found.freed:
                    renames.freed_elements[start_node.kind, section] = found.freed
                if section == SchemaOperationSection.ATTRIBUTES:
                    attribute_name_changes[start_node.kind] = list(found.name_changes.values())

        for start_node, end_node in kept_kinds:
            # The renames of a generic also run on the nodes of each kind that inherits it.
            holders = [start_node.kind, *(start_node.inherit_from if isinstance(start_node, NodeSchema) else [])]
            self._refuse_a_name_passed_between_attributes(
                kind=end_node.kind,
                names=[change for holder in holders for change in attribute_name_changes.get(holder, [])],
            )
        if reused_kinds := self._reused_kinds(start_schema=start_schema, end_schema=end_schema):
            raise SchemaNameReusedError(kind=reused_kinds[0])
        return renames

    def _reused_kinds(self, *, start_schema: SchemaBranch, end_schema: SchemaBranch) -> list[str]:
        """Return the kinds of the end schema that hold the name of another kind of the start schema, sorted."""
        start_ids = start_schema.get_all_kind_id_map(nodes_and_generics_only=True)
        return sorted(
            kind
            for kind, kind_id in end_schema.get_all_kind_id_map(nodes_and_generics_only=True).items()
            if kind in start_ids and not self._is_same(start_ids[kind], kind_id)
        )

    def _find_element_renames(
        self, *, section: SchemaOperationSection, start_node: MainSchemaTypes, end_node: MainSchemaTypes
    ) -> _SectionRenames:
        name_changes: dict[str, tuple[str, str]] = {}
        lost_elements: dict[str, str] = {}
        for start_element in section_elements(node=start_node, section=section):
            if start_element.inherited or start_element.id is None:
                continue
            end_element = find_element_by_id(node=end_node, section=section, element_id=start_element.id)
            if end_element is None:
                lost_elements[start_element.id] = start_element.name
            elif end_element.name != start_element.name:
                name_changes[start_element.id] = (start_element.name, end_element.name)

        # A node cannot hold two fields with one name, whether the other is an attribute, a relationship or an inherited one.
        taken_names = {
            element.name
            for end_section in SchemaOperationSection
            for element in section_elements(node=end_node, section=end_section)
        }
        return _SectionRenames(
            name_changes=name_changes,
            freed={element_id for element_id, name in lost_elements.items() if name in taken_names},
        )

    def _refuse_a_name_passed_between_attributes(self, *, kind: str, names: list[tuple[str, str]]) -> None:
        # The data migrations of the attribute renames of one schema change find the attributes by name, in no order.
        passed_names = {old_name for old_name, _ in names} & {new_name for _, new_name in names}
        if not passed_names:
            return
        attributes = {
            name
            for old_name, new_name in names
            if old_name in passed_names or new_name in passed_names
            for name in (old_name, new_name)
        }
        raise SchemaAttributeRenameChainError(kind=kind, attributes=sorted(attributes))

    def _renames_file(self, *, start_schema: SchemaBranch, renames: _Renames) -> SchemaRoot:
        """Return the kinds of the start schema that a rename changes, each with the names of the end schema."""
        new_kinds = {old_kind: new_name.kind for old_kind, new_name in renames.kinds.items()}
        definitions: list[tuple[MainSchemaTypes, Definition]] = []
        for kind in start_schema.node_and_generic_names:
            node = start_schema.get(name=kind, duplicate=False)
            # Applying a rename or a removal rewrites each path property that the file does not state.
            definition = {
                name: value for name, value in self._definition(node=node).items() if name not in SCHEMA_PATH_PROPERTIES
            }
            renamed = deepcopy(definition)
            if node.kind in renames.kinds:
                renamed[NAME_KEY] = renames.kinds[node.kind].name
                renamed[NAMESPACE_KEY] = renames.kinds[node.kind].namespace
            self._rename_kinds(definition=renamed, property_names=SCHEMA_KIND_PROPERTIES_NAMING_KINDS, kinds=new_kinds)
            for section in SchemaOperationSection:
                new_names = renames.elements.get((node.kind, section), {})
                freed = renames.freed_elements.get((node.kind, section), set())
                for element in self._elements(definition=renamed, section=section):
                    element_id = element.get(INSTANCE_ID_KEY)
                    if isinstance(element_id, str) and element_id in new_names:
                        element[NAME_KEY] = new_names[element_id]
                    if isinstance(element_id, str) and element_id in freed:
                        element[STATE_KEY] = HashableModelState.ABSENT.value
                    if section == SchemaOperationSection.RELATIONSHIPS:
                        self._rename_kinds(
                            definition=element,
                            property_names=SCHEMA_RELATIONSHIP_PROPERTIES_NAMING_KINDS,
                            kinds=new_kinds,
                        )
                if freed:
                    # An operation reads the first element that the file states under a name, so a removed one comes last.
                    elements = self._elements(definition=renamed, section=section)
                    renamed[section.value] = [
                        *[element for element in elements if element.get(INSTANCE_ID_KEY) not in freed],
                        *[element for element in elements if element.get(INSTANCE_ID_KEY) in freed],
                    ]
            if renamed != definition:
                definitions.append((node, renamed))
        return self._schema_file(definitions=definitions)

    def _rename_kinds(self, *, definition: Definition, property_names: tuple[str, ...], kinds: dict[str, str]) -> None:
        for property_name in property_names:
            if property_name in definition:
                definition[property_name] = self._renamed_kinds(value=definition[property_name], kinds=kinds)

    def _renamed_kinds(self, *, value: JsonValue, kinds: dict[str, str]) -> JsonValue:
        if isinstance(value, str):
            return kinds.get(value, value)
        if isinstance(value, list):
            return [self._renamed_kinds(value=item, kinds=kinds) for item in value]
        return value

    def _elements(self, *, definition: Definition, section: SchemaOperationSection) -> list[Definition]:
        elements = definition.get(section.value)
        if not isinstance(elements, list):
            return []
        return [element for element in elements if isinstance(element, dict)]

    def _difference_file(self, *, start_schema: SchemaBranch, end_schema: SchemaBranch) -> SchemaRoot:
        """Return the kinds that differ between two schemas that name each kind and element alike, as the end schema holds them.

        A kind, an attribute, a relationship or a dropdown choice that only the start schema holds is stated as absent.
        """
        diff = start_schema.diff(other=end_schema)
        definitions: list[tuple[MainSchemaTypes, Definition]] = []
        for kind in sorted(diff.removed):
            node = start_schema.get(name=kind, duplicate=False)
            definitions.append((node, {**self._definition(node=node), STATE_KEY: HashableModelState.ABSENT.value}))
        for kind in sorted(diff.added):
            node = end_schema.get(name=kind, duplicate=False)
            definitions.append((node, self._definition(node=node)))
        for kind in sorted(diff.changed):
            node = end_schema.get(name=kind, duplicate=False)
            definitions.append(
                (node, self._definition(node=node, start_node=self._same_kind(schema=start_schema, node=node)))
            )
        return self._schema_file(definitions=definitions)

    def _same_kind(self, *, schema: SchemaBranch, node: MainSchemaTypes) -> MainSchemaTypes | None:
        if node.id is not None and (same := schema.get_node_or_generic_by_id_or_none(id=node.id, duplicate=False)):
            return same
        named = schema.get(name=node.kind, duplicate=False)
        return named if self._is_same(named.id, node.id) else None

    def _definition(self, *, node: MainSchemaTypes, start_node: MainSchemaTypes | None = None) -> Definition:
        """Return a kind as a schema file states it: its ID, the values that are set, and the elements that it defines itself.

        Args:
            start_node: The same kind in the schema that the file is laid over. Each element and each dropdown
                choice that this kind defines and that `node` does not is then stated as absent.

        """
        definition: Definition = node.model_dump(
            mode="json", exclude_none=True, serialize_as_any=True, exclude={USED_BY_PROPERTY, *SECTION_KEYS}
        )
        for section in SchemaOperationSection:
            elements: list[JsonValue] = []
            for element in section_elements(node=node, section=section):
                if element.inherited:
                    continue
                element_definition = self._element_definition(element=element)
                start_element = (
                    self._same_element(node=start_node, section=section, element=element)
                    if start_node is not None
                    else None
                )
                if start_element is not None:
                    self._state_removed_choices(
                        definition=element_definition, start_element=start_element, element=element
                    )
                    if start_element.inherited:
                        # An inherited element has no ID, so the ID of the one that replaces it would read as a changed value.
                        element_definition.pop(INSTANCE_ID_KEY, None)
                elements.append(element_definition)
            if start_node is not None:
                for start_element in section_elements(node=start_node, section=section):
                    if start_element.inherited:
                        continue
                    kept = self._same_element(node=node, section=section, element=start_element)
                    if kept is None or kept.inherited:
                        elements.append(
                            {
                                **self._element_definition(element=start_element),
                                STATE_KEY: HashableModelState.ABSENT.value,
                            }
                        )
            definition[section.value] = elements
        return definition

    def _element_definition(self, *, element: AttributeSchema | RelationshipSchema) -> Definition:
        definition: Definition = element.model_dump(mode="json", exclude_none=True, serialize_as_any=True)
        return definition

    def _same_element(
        self, *, node: MainSchemaTypes, section: SchemaOperationSection, element: AttributeSchema | RelationshipSchema
    ) -> AttributeSchema | RelationshipSchema | None:
        if element.id is not None and (same := find_element_by_id(node=node, section=section, element_id=element.id)):
            return same
        named = find_element(node=node, section=section, name=element.name)
        return named if named is not None and self._is_same(named.id, element.id) else None

    def _is_same(self, first_id: str | None, second_id: str | None) -> bool:
        """Return whether two kinds or elements with these IDs are the same one, which holds when either has no ID."""
        return first_id is None or second_id is None or first_id == second_id

    def _state_removed_choices(
        self,
        *,
        definition: Definition,
        start_element: AttributeSchema | RelationshipSchema,
        element: AttributeSchema | RelationshipSchema,
    ) -> None:
        kept_names = set(self._choice_names(element=element))
        removed: list[JsonValue] = [
            {NAME_KEY: name, STATE_KEY: HashableModelState.ABSENT.value}
            for name in self._choice_names(element=start_element)
            if name not in kept_names
        ]
        if not removed:
            return
        stated = definition.get(CHOICES_KEY)
        definition[CHOICES_KEY] = [*(stated if isinstance(stated, list) else []), *removed]

    def _choice_names(self, *, element: AttributeSchema | RelationshipSchema) -> list[str]:
        if isinstance(element, RelationshipSchema) or element.choices is None:
            return []
        return [choice.name for choice in element.choices]

    def _schema_file(self, *, definitions: list[tuple[MainSchemaTypes, Definition]]) -> SchemaRoot:
        return SchemaRoot.model_validate(
            {
                "generics": [definition for node, definition in definitions if isinstance(node, GenericSchema)],
                "nodes": [definition for node, definition in definitions if not isinstance(node, GenericSchema)],
            }
        )
