"""The changes and the contexts of the matrix that checks that every item of a schema change has a cause.

A case is one change of a schema file. A context is the schema that the change is made in. Each case runs in each
context where it loads, and the pairs that a context leaves out are listed with their reason.

Every context states the same kinds around the kind under test, with the same IDs in the base schema and in each
schema file, so that a file renames a kind or an element by its ID:

- `MatrixRack`, the peer of a parent relationship of the kind under test;
- `MatrixCable`, the peer of three relationships, with a parent relationship to `MatrixRack`;
- `MatrixPatch`, a node that no kind refers to, which a relationship can take as its new peer;
- `MatrixSpare`, a generic that no node inherits from;
- `MatrixArea`, a hierarchical generic that no node inherits from.

A case changes one of three kinds of a context: the kind under test, which holds the attributes and the
relationships; the node, which takes the properties that only a node has; or the generic, which takes the properties
that only a generic has. In the context of a node, the kind under test and the node are the same kind.

The base schema of a context can hold a value that no schema file of the context states, which the load keeps: the
generic of `generic_with_inheriting_node` has a uniqueness constraint of `serial` and `role`, which the node inherits.

The legacy `regex`, `min_length` and `max_length` that an attribute states outside `parameters` are the
`attribute_regex`, `attribute_min_length` and `attribute_max_length` cases. A change of `parameters` whole is a change
of the attribute kind that changes the class of its parameters. The rename of a kind that has a template is the pair
of `kind_name` and `node_with_template`.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING

from infrahub.core.constants import HashableModelState, RelationshipCardinality, RelationshipKind
from infrahub.core.schema import (
    AttributeSchema,
    DropdownChoice,
    GenericSchema,
    NodeSchema,
    RelationshipSchema,
    SchemaRoot,
)
from infrahub.core.schema.attribute_parameters import (
    NumberAttributeParameters,
    NumberPoolParameters,
    NumberPoolRangeParameters,
    TextAttributeParameters,
)
from infrahub.core.schema.attribute_schema import NumberAttributeSchema, NumberPoolSchema, TextAttributeSchema
from tests.unit.core.schema_change.helpers import BOUNDS_POOL_PARAMETERS, RANGES_POOL_PARAMETERS

if TYPE_CHECKING:
    from collections.abc import Callable

MATRIX_NAMESPACE = "Matrix"
MOVED_NAMESPACE = "Lab"
MATRIX_ID_NAMESPACE = uuid.UUID("5d8e2f4a-7b1c-4e93-a6d0-2c9f8b3e1a57")
"""The namespace of the IDs that every context gives its kinds, attributes and relationships, from their names."""

DEVICE_KIND = f"{MATRIX_NAMESPACE}Device"
EQUIPMENT_KIND = f"{MATRIX_NAMESPACE}Equipment"
LOCATION_KIND = f"{MATRIX_NAMESPACE}Location"
REGION_KIND = f"{MATRIX_NAMESPACE}Region"
RACK_KIND = f"{MATRIX_NAMESPACE}Rack"
CABLE_KIND = f"{MATRIX_NAMESPACE}Cable"
PATCH_KIND = f"{MATRIX_NAMESPACE}Patch"
SPARE_KIND = f"{MATRIX_NAMESPACE}Spare"
AREA_KIND = f"{MATRIX_NAMESPACE}Area"
SHELF_NAME = "Shelf"

NAME_ATTRIBUTE = "name"
SERIAL_ATTRIBUTE = "serial"
CODE_ATTRIBUTE = "code"
LEGACY_CODE_ATTRIBUTE = "legacy_code"
HOSTNAME_ATTRIBUTE = "hostname"
ASSET_TAG_ATTRIBUTE = "asset_tag"
STATUS_ATTRIBUTE = "status"
ROLE_ATTRIBUTE = "role"
WEIGHT_ATTRIBUTE = "weight"
COUNTER_ATTRIBUTE = "counter"
POOL_ATTRIBUTE = "pool"
RACK_RELATIONSHIP = "rack"
UPLINK_RELATIONSHIP = "uplink"
CONSOLE_RELATIONSHIP = "console"
CABLES_RELATIONSHIP = "cables"

ROLE_VALUES = ["access", "core"]
CODE_REGEX = r"^[a-z]+$"


def _stable_id(path: str) -> str:
    return str(uuid.uuid5(MATRIX_ID_NAMESPACE, path))


def _with_stable_ids(root: SchemaRoot) -> SchemaRoot:
    for item in _kinds_of(root):
        item.id = _stable_id(item.kind)
        for attribute in item.attributes:
            attribute.id = _stable_id(f"{item.kind}/{attribute.name}")
        for relationship in item.relationships:
            relationship.id = _stable_id(f"{item.kind}/{relationship.name}")
    return root


def _kinds_of(root: SchemaRoot) -> list[NodeSchema | GenericSchema]:
    kinds: list[NodeSchema | GenericSchema] = [*root.generics]
    kinds.extend(root.nodes)
    return kinds


def _subject_attributes(*, unique_name: bool) -> list[AttributeSchema]:
    return [
        TextAttributeSchema(name=NAME_ATTRIBUTE, kind="Text", unique=unique_name),
        TextAttributeSchema(name=SERIAL_ATTRIBUTE, kind="Text"),
        TextAttributeSchema(
            name=CODE_ATTRIBUTE,
            kind="Text",
            optional=True,
            parameters=TextAttributeParameters(regex=CODE_REGEX, min_length=1, max_length=64),
        ),
        TextAttributeSchema(name=LEGACY_CODE_ATTRIBUTE, kind="Text", optional=True),
        AttributeSchema(
            name=STATUS_ATTRIBUTE,
            kind="Dropdown",
            optional=True,
            choices=[DropdownChoice(name="active", color="#2e7d32"), DropdownChoice(name="retired", color="#c62828")],
        ),
        TextAttributeSchema(name=ROLE_ATTRIBUTE, kind="Text", optional=True, enum=list(ROLE_VALUES)),
        NumberAttributeSchema(
            name=WEIGHT_ATTRIBUTE,
            kind="Number",
            optional=True,
            parameters=NumberAttributeParameters(min_value=0, max_value=1000, excluded_values="13"),
        ),
        NumberPoolSchema(
            name=COUNTER_ATTRIBUTE,
            kind="NumberPool",
            read_only=True,
            parameters=NumberPoolParameters.model_validate(BOUNDS_POOL_PARAMETERS),
        ),
        NumberPoolSchema(
            name=POOL_ATTRIBUTE,
            kind="NumberPool",
            read_only=True,
            parameters=NumberPoolParameters.model_validate(RANGES_POOL_PARAMETERS),
        ),
    ]


def _subject_relationships() -> list[RelationshipSchema]:
    return [
        RelationshipSchema(
            name=RACK_RELATIONSHIP,
            peer=RACK_KIND,
            kind=RelationshipKind.PARENT,
            cardinality=RelationshipCardinality.ONE,
            optional=False,
        ),
        RelationshipSchema(
            name=UPLINK_RELATIONSHIP,
            peer=CABLE_KIND,
            identifier="matrix_uplink",
            kind=RelationshipKind.GENERIC,
            cardinality=RelationshipCardinality.ONE,
            optional=False,
        ),
        RelationshipSchema(
            name=CONSOLE_RELATIONSHIP,
            peer=CABLE_KIND,
            identifier="matrix_console",
            kind=RelationshipKind.GENERIC,
            cardinality=RelationshipCardinality.ONE,
            optional=True,
        ),
        RelationshipSchema(
            name=CABLES_RELATIONSHIP,
            peer=CABLE_KIND,
            identifier="matrix_cables",
            kind=RelationshipKind.GENERIC,
            cardinality=RelationshipCardinality.MANY,
            optional=True,
        ),
    ]


def _surrounding_kinds() -> SchemaRoot:
    return SchemaRoot(
        generics=[
            GenericSchema(
                name="Spare",
                namespace=MATRIX_NAMESPACE,
                generate_profile=False,
                attributes=[TextAttributeSchema(name="spare_note", kind="Text", optional=True)],
            ),
            GenericSchema(
                name="Area",
                namespace=MATRIX_NAMESPACE,
                hierarchical=True,
                generate_profile=False,
                attributes=[TextAttributeSchema(name="area_code", kind="Text", optional=True)],
            ),
        ],
        nodes=[
            NodeSchema(
                name="Rack",
                namespace=MATRIX_NAMESPACE,
                generate_profile=False,
                human_friendly_id=["name__value"],
                attributes=[TextAttributeSchema(name=NAME_ATTRIBUTE, kind="Text", unique=True)],
            ),
            NodeSchema(
                name="Cable",
                namespace=MATRIX_NAMESPACE,
                generate_profile=False,
                human_friendly_id=["name__value"],
                attributes=[TextAttributeSchema(name=NAME_ATTRIBUTE, kind="Text", unique=True)],
                relationships=[
                    RelationshipSchema(
                        name=RACK_RELATIONSHIP,
                        peer=RACK_KIND,
                        kind=RelationshipKind.PARENT,
                        cardinality=RelationshipCardinality.ONE,
                        optional=False,
                    )
                ],
            ),
            NodeSchema(
                name="Patch",
                namespace=MATRIX_NAMESPACE,
                generate_profile=False,
                human_friendly_id=["name__value"],
                attributes=[TextAttributeSchema(name=NAME_ATTRIBUTE, kind="Text", unique=True)],
            ),
        ],
    )


def _device(
    *, generate_profile: bool = False, generate_template: bool = False, human_friendly_id: bool = True
) -> NodeSchema:
    return NodeSchema(
        name="Device",
        namespace=MATRIX_NAMESPACE,
        generate_profile=generate_profile,
        generate_template=generate_template,
        human_friendly_id=["name__value"] if human_friendly_id else None,
        attributes=_subject_attributes(unique_name=human_friendly_id),
        relationships=_subject_relationships(),
    )


def _turn_on_parent_kind_template(root: SchemaRoot) -> None:
    # The template of a node with a parent relationship points at the template of the parent kind.
    for node in root.nodes:
        if node.kind == RACK_KIND:
            node.generate_template = True


def _with_surrounding_kinds(*, generics: list[GenericSchema], nodes: list[NodeSchema]) -> SchemaRoot:
    surrounding = _surrounding_kinds()
    return SchemaRoot(generics=[*surrounding.generics, *generics], nodes=[*surrounding.nodes, *nodes])


def _node_context() -> SchemaRoot:
    return _with_surrounding_kinds(generics=[], nodes=[_device()])


def _generic_context() -> SchemaRoot:
    equipment = GenericSchema(
        name="Equipment",
        namespace=MATRIX_NAMESPACE,
        generate_profile=False,
        human_friendly_id=["name__value"],
        attributes=_subject_attributes(unique_name=True),
        relationships=_subject_relationships(),
    )
    device = NodeSchema(
        name="Device",
        namespace=MATRIX_NAMESPACE,
        generate_profile=False,
        generate_template=False,
        inherit_from=[EQUIPMENT_KIND],
    )
    return _with_surrounding_kinds(generics=[equipment], nodes=[device])


def _constrain_serial_and_role_of_the_generic(root: SchemaRoot) -> None:
    for generic in root.generics:
        if generic.kind == EQUIPMENT_KIND:
            generic.uniqueness_constraints = [[f"{SERIAL_ATTRIBUTE}__value", f"{ROLE_ATTRIBUTE}__value"]]


def _profile_context() -> SchemaRoot:
    return _with_surrounding_kinds(generics=[], nodes=[_device(generate_profile=True)])


def _template_context() -> SchemaRoot:
    root = _with_surrounding_kinds(generics=[], nodes=[_device(generate_template=True)])
    _turn_on_parent_kind_template(root)
    return root


def _hierarchy_context() -> SchemaRoot:
    location = GenericSchema(
        name="Location",
        namespace=MATRIX_NAMESPACE,
        hierarchical=True,
        generate_profile=False,
        attributes=[TextAttributeSchema(name="shortname", kind="Text", optional=True)],
    )
    region = NodeSchema(
        name="Region",
        namespace=MATRIX_NAMESPACE,
        generate_profile=False,
        inherit_from=[LOCATION_KIND],
        parent="",
        children=DEVICE_KIND,
        human_friendly_id=["name__value"],
        attributes=[TextAttributeSchema(name=NAME_ATTRIBUTE, kind="Text", unique=True)],
    )
    device = _device()
    device.inherit_from = [LOCATION_KIND]
    device.parent = REGION_KIND
    device.children = ""
    return _with_surrounding_kinds(generics=[location], nodes=[region, device])


def _kind_without_human_friendly_id_context() -> SchemaRoot:
    return _with_surrounding_kinds(generics=[], nodes=[_device(human_friendly_id=False)])


@dataclass(frozen=True)
class MatrixContext:
    name: str
    definitions: Callable[[], SchemaRoot]
    """Builds the kinds of the context on each call, without IDs."""

    subject_kind: str
    """The kind that holds the attributes and the relationships that a case changes."""

    node_kind: str
    """The node whose properties that only a node has a case changes."""

    generic_kind: str | None
    """The generic whose properties that only a generic has a case changes, when the context has one."""

    base_change: Callable[[SchemaRoot], None] | None = None
    """Changes the kinds that the base schema is loaded from, for a value that the branch holds and no file states."""

    def schema_file(self) -> SchemaRoot:
        """Return a new copy of the kinds of the context, with the IDs that the base schema holds."""
        return _with_stable_ids(self.definitions())

    def base_schema_file(self) -> SchemaRoot:
        """Return a new copy of the kinds that the base schema of the context is loaded from."""
        schema_file = self.schema_file()
        if self.base_change is not None:
            self.base_change(schema_file)
        return schema_file


NODE_CONTEXT = MatrixContext(
    name="node", definitions=_node_context, subject_kind=DEVICE_KIND, node_kind=DEVICE_KIND, generic_kind=None
)
GENERIC_CONTEXT = MatrixContext(
    name="generic_with_inheriting_node",
    definitions=_generic_context,
    subject_kind=EQUIPMENT_KIND,
    node_kind=DEVICE_KIND,
    generic_kind=EQUIPMENT_KIND,
    base_change=_constrain_serial_and_role_of_the_generic,
)
PROFILE_CONTEXT = MatrixContext(
    name="node_with_profile",
    definitions=_profile_context,
    subject_kind=DEVICE_KIND,
    node_kind=DEVICE_KIND,
    generic_kind=None,
)
TEMPLATE_CONTEXT = MatrixContext(
    name="node_with_template",
    definitions=_template_context,
    subject_kind=DEVICE_KIND,
    node_kind=DEVICE_KIND,
    generic_kind=None,
)
HIERARCHY_CONTEXT = MatrixContext(
    name="hierarchical_generic",
    definitions=_hierarchy_context,
    subject_kind=DEVICE_KIND,
    node_kind=DEVICE_KIND,
    generic_kind=LOCATION_KIND,
)
NO_HUMAN_FRIENDLY_ID_CONTEXT = MatrixContext(
    name="kind_without_human_friendly_id",
    definitions=_kind_without_human_friendly_id_context,
    subject_kind=DEVICE_KIND,
    node_kind=DEVICE_KIND,
    generic_kind=None,
)

MATRIX_CONTEXTS: list[MatrixContext] = [
    NODE_CONTEXT,
    GENERIC_CONTEXT,
    PROFILE_CONTEXT,
    TEMPLATE_CONTEXT,
    HIERARCHY_CONTEXT,
    NO_HUMAN_FRIENDLY_ID_CONTEXT,
]


@dataclass(frozen=True)
class MatrixFile:
    """A schema file that states every kind of a context, which a case changes in place."""

    root: SchemaRoot
    context: MatrixContext

    def kind(self, kind: str) -> NodeSchema | GenericSchema:
        """Return the kind of the file.

        Raises:
            ValueError: When the file does not state the kind.

        """
        for item in _kinds_of(self.root):
            if item.kind == kind:
                return item
        raise ValueError(f"the schema file of {self.context.name} does not state {kind}")

    @property
    def subject(self) -> NodeSchema | GenericSchema:
        return self.kind(self.context.subject_kind)

    @property
    def node(self) -> NodeSchema:
        """Return the node of the context.

        Raises:
            TypeError: When the node of the context is not a node.

        """
        node = self.kind(self.context.node_kind)
        if not isinstance(node, NodeSchema):
            raise TypeError(f"{self.context.node_kind} is not a node")
        return node

    @property
    def generic(self) -> GenericSchema:
        """Return the generic of the context.

        Raises:
            ValueError: When the context has no generic.
            TypeError: When the generic of the context is not a generic.

        """
        if self.context.generic_kind is None:
            raise ValueError(f"{self.context.name} has no generic")
        generic = self.kind(self.context.generic_kind)
        if not isinstance(generic, GenericSchema):
            raise TypeError(f"{self.context.generic_kind} is not a generic")
        return generic

    def rename_subject(self, *, name: str | None = None, namespace: str | None = None) -> None:
        """Rename the kind under test and every reference to it that the file states, as a user's file does."""
        subject = self.subject
        old_kind = subject.kind
        if name is not None:
            subject.name = name
        if namespace is not None:
            subject.namespace = namespace
        new_kind = subject.kind
        for item in _kinds_of(self.root):
            if isinstance(item, NodeSchema):
                if old_kind in item.inherit_from:
                    item.inherit_from = [new_kind if kind == old_kind else kind for kind in item.inherit_from]
                if item.parent == old_kind:
                    item.parent = new_kind
                if item.children == old_kind:
                    item.children = new_kind
            for relationship in item.relationships:
                if relationship.peer == old_kind:
                    relationship.peer = new_kind


@dataclass(frozen=True)
class MatrixCase:
    name: str
    change: Callable[[MatrixFile], None]
    """Changes the schema file of a context in place."""


def _rename_kind(schema_file: MatrixFile) -> None:
    schema_file.rename_subject(name=f"{schema_file.subject.name}Renamed")


def _move_kind_to_another_namespace(schema_file: MatrixFile) -> None:
    schema_file.rename_subject(namespace=MOVED_NAMESPACE)


def _add_uniqueness_constraint(schema_file: MatrixFile) -> None:
    subject = schema_file.subject
    subject.uniqueness_constraints = [*(subject.uniqueness_constraints or []), [f"{SERIAL_ATTRIBUTE}__value"]]


def add_generic_to_inherit_from(schema_file: MatrixFile) -> None:
    node = schema_file.node
    node.inherit_from = [*node.inherit_from, SPARE_KIND]


def _set_hierarchy(schema_file: MatrixFile) -> None:
    schema_file.node.hierarchy = AREA_KIND


def _set_parent_to_own_kind(schema_file: MatrixFile) -> None:
    node = schema_file.node
    node.parent = node.kind


def _set_children_to_own_kind(schema_file: MatrixFile) -> None:
    node = schema_file.node
    node.children = node.kind


def _toggle_generate_profile(schema_file: MatrixFile) -> None:
    subject = schema_file.subject
    subject.generate_profile = not subject.generate_profile


def _toggle_generate_template(schema_file: MatrixFile) -> None:
    node = schema_file.node
    node.generate_template = not node.generate_template
    if node.generate_template:
        _turn_on_parent_kind_template(schema_file.root)


def _toggle_hierarchical(schema_file: MatrixFile) -> None:
    generic = schema_file.generic
    generic.hierarchical = not generic.hierarchical


def _change_attribute_kind(schema_file: MatrixFile) -> None:
    schema_file.subject.get_attribute(name=SERIAL_ATTRIBUTE).kind = "TextArea"


def rename_attribute_named_by_path_properties(schema_file: MatrixFile) -> None:
    subject = schema_file.subject
    subject.get_attribute(name=NAME_ATTRIBUTE).name = HOSTNAME_ATTRIBUTE
    if subject.human_friendly_id:
        subject.human_friendly_id = [
            path.replace(f"{NAME_ATTRIBUTE}__", f"{HOSTNAME_ATTRIBUTE}__", 1) for path in subject.human_friendly_id
        ]


def _make_attribute_optional(schema_file: MatrixFile) -> None:
    schema_file.subject.get_attribute(name=SERIAL_ATTRIBUTE).optional = True


def _make_attribute_read_only(schema_file: MatrixFile) -> None:
    schema_file.subject.get_attribute(name=SERIAL_ATTRIBUTE).read_only = True


def make_attribute_unique(schema_file: MatrixFile) -> None:
    schema_file.subject.get_attribute(name=SERIAL_ATTRIBUTE).unique = True


def _add_dropdown_choice(schema_file: MatrixFile) -> None:
    status = schema_file.subject.get_attribute(name=STATUS_ATTRIBUTE)
    status.choices = [*(status.choices or []), DropdownChoice(name="planned", color="#1565c0")]


def _add_enum_value(schema_file: MatrixFile) -> None:
    schema_file.subject.get_attribute(name=ROLE_ATTRIBUTE).enum = [*ROLE_VALUES, "edge"]


def _set_legacy_min_length(schema_file: MatrixFile) -> None:
    schema_file.subject.get_attribute(name=LEGACY_CODE_ATTRIBUTE).min_length = 2


def _set_legacy_max_length(schema_file: MatrixFile) -> None:
    schema_file.subject.get_attribute(name=LEGACY_CODE_ATTRIBUTE).max_length = 40


def _set_legacy_regex(schema_file: MatrixFile) -> None:
    schema_file.subject.get_attribute(name=LEGACY_CODE_ATTRIBUTE).regex = r"^[A-Z0-9]+$"


def _change_attribute_kind_and_class_of_parameters(schema_file: MatrixFile) -> None:
    subject = schema_file.subject
    serial = subject.get_attribute(name=SERIAL_ATTRIBUTE)
    subject.attributes = [
        NumberAttributeSchema(id=serial.id, name=SERIAL_ATTRIBUTE, kind="Number")
        if attribute.name == SERIAL_ATTRIBUTE
        else attribute
        for attribute in subject.attributes
    ]


def _text_parameters(schema_file: MatrixFile) -> TextAttributeParameters:
    parameters = schema_file.subject.get_attribute(name=CODE_ATTRIBUTE).parameters
    if not isinstance(parameters, TextAttributeParameters):
        raise TypeError(f"{CODE_ATTRIBUTE} has no text parameters")
    return parameters


def _number_parameters(schema_file: MatrixFile) -> NumberAttributeParameters:
    parameters = schema_file.subject.get_attribute(name=WEIGHT_ATTRIBUTE).parameters
    if not isinstance(parameters, NumberAttributeParameters):
        raise TypeError(f"{WEIGHT_ATTRIBUTE} has no number parameters")
    return parameters


def _number_pool_parameters(*, schema_file: MatrixFile, attribute_name: str) -> NumberPoolParameters:
    parameters = schema_file.subject.get_attribute(name=attribute_name).parameters
    if not isinstance(parameters, NumberPoolParameters):
        raise TypeError(f"{attribute_name} has no number pool parameters")
    return parameters


def _change_text_min_length(schema_file: MatrixFile) -> None:
    _text_parameters(schema_file).min_length = 3


def _change_text_max_length(schema_file: MatrixFile) -> None:
    _text_parameters(schema_file).max_length = 32


def _change_text_regex(schema_file: MatrixFile) -> None:
    _text_parameters(schema_file).regex = r"^[a-z0-9]+$"


def _change_number_min_value(schema_file: MatrixFile) -> None:
    _number_parameters(schema_file).min_value = 1


def _change_number_max_value(schema_file: MatrixFile) -> None:
    _number_parameters(schema_file).max_value = 500


def _change_number_excluded_values(schema_file: MatrixFile) -> None:
    _number_parameters(schema_file).excluded_values = "13,17"


def _change_number_pool_start_range(schema_file: MatrixFile) -> None:
    _number_pool_parameters(schema_file=schema_file, attribute_name=COUNTER_ATTRIBUTE).start_range = 100


def _change_number_pool_end_range(schema_file: MatrixFile) -> None:
    _number_pool_parameters(schema_file=schema_file, attribute_name=COUNTER_ATTRIBUTE).end_range = 2000


def _change_number_pool_ranges(schema_file: MatrixFile) -> None:
    _number_pool_parameters(schema_file=schema_file, attribute_name=POOL_ATTRIBUTE).ranges = [
        NumberPoolRangeParameters(start=1, end=10),
        NumberPoolRangeParameters(start=300, end=400),
    ]


def _set_number_pool_allocation_scope(schema_file: MatrixFile) -> None:
    _number_pool_parameters(schema_file=schema_file, attribute_name=COUNTER_ATTRIBUTE).allocation_scope = [
        RACK_RELATIONSHIP
    ]


def _rename_relationship(schema_file: MatrixFile) -> None:
    schema_file.subject.get_relationship(name=UPLINK_RELATIONSHIP).name = "upstream"


def _change_relationship_peer(schema_file: MatrixFile) -> None:
    schema_file.subject.get_relationship(name=UPLINK_RELATIONSHIP).peer = PATCH_KIND


def _change_relationship_cardinality(schema_file: MatrixFile) -> None:
    schema_file.subject.get_relationship(name=UPLINK_RELATIONSHIP).cardinality = RelationshipCardinality.MANY


def _make_relationship_mandatory(schema_file: MatrixFile) -> None:
    schema_file.subject.get_relationship(name=CONSOLE_RELATIONSHIP).optional = False


def _change_relationship_min_count(schema_file: MatrixFile) -> None:
    schema_file.subject.get_relationship(name=CABLES_RELATIONSHIP).min_count = 1


def _change_relationship_max_count(schema_file: MatrixFile) -> None:
    schema_file.subject.get_relationship(name=CABLES_RELATIONSHIP).max_count = 10


def _set_relationship_common_parent(schema_file: MatrixFile) -> None:
    schema_file.subject.get_relationship(name=CABLES_RELATIONSHIP).common_parent = RACK_RELATIONSHIP


def _add_kind(schema_file: MatrixFile) -> None:
    schema_file.root.nodes.append(
        NodeSchema(
            name=SHELF_NAME,
            namespace=MATRIX_NAMESPACE,
            generate_profile=False,
            human_friendly_id=["name__value"],
            attributes=[TextAttributeSchema(name=NAME_ATTRIBUTE, kind="Text", unique=True)],
        )
    )


def _remove_node(schema_file: MatrixFile) -> None:
    node = schema_file.node
    node.state = HashableModelState.ABSENT
    # A file that removes a kind also stops naming it in the hierarchy of the other kinds.
    for item in schema_file.root.nodes:
        if item.parent == node.kind:
            item.parent = ""
        if item.children == node.kind:
            item.children = ""


def add_attribute(schema_file: MatrixFile) -> None:
    schema_file.subject.attributes.append(TextAttributeSchema(name=ASSET_TAG_ATTRIBUTE, kind="Text", optional=True))


def remove_attribute(schema_file: MatrixFile) -> None:
    schema_file.subject.get_attribute(name=ROLE_ATTRIBUTE).state = HashableModelState.ABSENT


def remove_attribute_named_by_path_properties(schema_file: MatrixFile) -> None:
    subject = schema_file.subject
    subject.get_attribute(name=NAME_ATTRIBUTE).state = HashableModelState.ABSENT
    if subject.human_friendly_id:
        subject.human_friendly_id = [
            path for path in subject.human_friendly_id if not path.startswith(f"{NAME_ATTRIBUTE}__")
        ]


def _remove_generic_from_inherit_from(schema_file: MatrixFile) -> None:
    node = schema_file.node
    node.inherit_from = node.inherit_from[1:]


def _add_relationship(schema_file: MatrixFile) -> None:
    schema_file.subject.relationships.append(
        RelationshipSchema(
            name="patches",
            peer=PATCH_KIND,
            kind=RelationshipKind.GENERIC,
            cardinality=RelationshipCardinality.MANY,
            optional=True,
        )
    )


def _remove_relationship(schema_file: MatrixFile) -> None:
    schema_file.subject.get_relationship(name=CABLES_RELATIONSHIP).state = HashableModelState.ABSENT


def _set_human_friendly_id_to_another_attribute(schema_file: MatrixFile) -> None:
    schema_file.subject.human_friendly_id = [f"{SERIAL_ATTRIBUTE}__value"]


def _set_default_value(schema_file: MatrixFile) -> None:
    schema_file.subject.get_attribute(name=SERIAL_ATTRIBUTE).default_value = "unknown"


def _deprecate_attribute(schema_file: MatrixFile) -> None:
    schema_file.subject.get_attribute(name=SERIAL_ATTRIBUTE).deprecation = "Use the code instead"


def _deprecate_relationship(schema_file: MatrixFile) -> None:
    schema_file.subject.get_relationship(name=UPLINK_RELATIONSHIP).deprecation = "Use the cables instead"


MATRIX_CASES: list[MatrixCase] = [
    MatrixCase(name="kind_name", change=_rename_kind),
    MatrixCase(name="kind_namespace", change=_move_kind_to_another_namespace),
    MatrixCase(name="kind_uniqueness_constraints", change=_add_uniqueness_constraint),
    MatrixCase(name="kind_generate_profile", change=_toggle_generate_profile),
    MatrixCase(name="node_inherit_from", change=add_generic_to_inherit_from),
    MatrixCase(name="node_inherit_from_entry_removed", change=_remove_generic_from_inherit_from),
    MatrixCase(name="node_hierarchy", change=_set_hierarchy),
    MatrixCase(name="node_parent", change=_set_parent_to_own_kind),
    MatrixCase(name="node_children", change=_set_children_to_own_kind),
    MatrixCase(name="generic_hierarchical", change=_toggle_hierarchical),
    MatrixCase(name="attribute_kind", change=_change_attribute_kind),
    MatrixCase(name="attribute_name", change=rename_attribute_named_by_path_properties),
    MatrixCase(name="attribute_optional", change=_make_attribute_optional),
    MatrixCase(name="attribute_read_only", change=_make_attribute_read_only),
    MatrixCase(name="attribute_unique", change=make_attribute_unique),
    MatrixCase(name="attribute_choices", change=_add_dropdown_choice),
    MatrixCase(name="attribute_enum", change=_add_enum_value),
    MatrixCase(name="attribute_min_length", change=_set_legacy_min_length),
    MatrixCase(name="attribute_max_length", change=_set_legacy_max_length),
    MatrixCase(name="attribute_regex", change=_set_legacy_regex),
    MatrixCase(name="attribute_parameters", change=_change_attribute_kind_and_class_of_parameters),
    MatrixCase(name="text_parameters_min_length", change=_change_text_min_length),
    MatrixCase(name="text_parameters_max_length", change=_change_text_max_length),
    MatrixCase(name="text_parameters_regex", change=_change_text_regex),
    MatrixCase(name="number_parameters_min_value", change=_change_number_min_value),
    MatrixCase(name="number_parameters_max_value", change=_change_number_max_value),
    MatrixCase(name="number_parameters_excluded_values", change=_change_number_excluded_values),
    MatrixCase(name="number_pool_parameters_start_range", change=_change_number_pool_start_range),
    MatrixCase(name="number_pool_parameters_end_range", change=_change_number_pool_end_range),
    MatrixCase(name="number_pool_parameters_ranges", change=_change_number_pool_ranges),
    MatrixCase(name="number_pool_parameters_allocation_scope", change=_set_number_pool_allocation_scope),
    MatrixCase(name="relationship_name", change=_rename_relationship),
    MatrixCase(name="relationship_peer", change=_change_relationship_peer),
    MatrixCase(name="relationship_cardinality", change=_change_relationship_cardinality),
    MatrixCase(name="relationship_optional", change=_make_relationship_mandatory),
    MatrixCase(name="relationship_min_count", change=_change_relationship_min_count),
    MatrixCase(name="relationship_max_count", change=_change_relationship_max_count),
    MatrixCase(name="relationship_common_parent", change=_set_relationship_common_parent),
    MatrixCase(name="kind_added", change=_add_kind),
    MatrixCase(name="kind_removed", change=_remove_node),
    MatrixCase(name="attribute_added", change=add_attribute),
    MatrixCase(name="attribute_removed", change=remove_attribute),
    MatrixCase(name="attribute_named_by_path_properties_removed", change=remove_attribute_named_by_path_properties),
    MatrixCase(name="relationship_added", change=_add_relationship),
    MatrixCase(name="relationship_removed", change=_remove_relationship),
    MatrixCase(name="kind_human_friendly_id", change=_set_human_friendly_id_to_another_attribute),
    MatrixCase(name="attribute_default_value", change=_set_default_value),
    MatrixCase(name="attribute_deprecation", change=_deprecate_attribute),
    MatrixCase(name="relationship_deprecation", change=_deprecate_relationship),
    MatrixCase(name="node_generate_template", change=_toggle_generate_template),
]


@dataclass(frozen=True)
class LeftOutPair:
    case: str
    context: str
    reason: str


NO_HIERARCHY_REASON = (
    "a node states `parent` or `children` only with a `hierarchy`, which the node of this context has not"
)
NO_GENERIC_REASON = "`hierarchical` is a property of a generic, and no node of this context inherits from a generic"
SECOND_HIERARCHY_REASON = "a node has one hierarchical generic, and the node of this context already inherits from one"
NO_INHERITED_GENERIC_REASON = "the node of this context inherits from no generic"
HIERARCHY_INHERITED_AGAIN_REASON = (
    "the `hierarchy` of the node adds its generic back to `inherit_from`, so the file changes nothing"
)
INHERITED_KIND_KEPT_REASON = (
    "processing refuses the load, because the node's inherited copy of the attribute keeps the kind it had before "
    "the load"
)
INHERITED_RELATIONSHIP_NAME_KEPT_REASON = (
    "processing refuses the load, because the node keeps its inherited copy of the relationship under the name it "
    "had before the load, beside a copy under the new name with the same identifier"
)

LEFT_OUT_PAIRS: list[LeftOutPair] = [
    LeftOutPair(case="node_parent", context=NODE_CONTEXT.name, reason=NO_HIERARCHY_REASON),
    LeftOutPair(case="node_parent", context=GENERIC_CONTEXT.name, reason=NO_HIERARCHY_REASON),
    LeftOutPair(case="node_parent", context=PROFILE_CONTEXT.name, reason=NO_HIERARCHY_REASON),
    LeftOutPair(case="node_parent", context=TEMPLATE_CONTEXT.name, reason=NO_HIERARCHY_REASON),
    LeftOutPair(case="node_parent", context=NO_HUMAN_FRIENDLY_ID_CONTEXT.name, reason=NO_HIERARCHY_REASON),
    LeftOutPair(case="node_children", context=NODE_CONTEXT.name, reason=NO_HIERARCHY_REASON),
    LeftOutPair(case="node_children", context=GENERIC_CONTEXT.name, reason=NO_HIERARCHY_REASON),
    LeftOutPair(case="node_children", context=PROFILE_CONTEXT.name, reason=NO_HIERARCHY_REASON),
    LeftOutPair(case="node_children", context=TEMPLATE_CONTEXT.name, reason=NO_HIERARCHY_REASON),
    LeftOutPair(case="node_children", context=NO_HUMAN_FRIENDLY_ID_CONTEXT.name, reason=NO_HIERARCHY_REASON),
    LeftOutPair(case="generic_hierarchical", context=NODE_CONTEXT.name, reason=NO_GENERIC_REASON),
    LeftOutPair(case="generic_hierarchical", context=PROFILE_CONTEXT.name, reason=NO_GENERIC_REASON),
    LeftOutPair(case="generic_hierarchical", context=TEMPLATE_CONTEXT.name, reason=NO_GENERIC_REASON),
    LeftOutPair(case="generic_hierarchical", context=NO_HUMAN_FRIENDLY_ID_CONTEXT.name, reason=NO_GENERIC_REASON),
    LeftOutPair(case="node_hierarchy", context=HIERARCHY_CONTEXT.name, reason=SECOND_HIERARCHY_REASON),
    LeftOutPair(case="node_inherit_from_entry_removed", context=NODE_CONTEXT.name, reason=NO_INHERITED_GENERIC_REASON),
    LeftOutPair(
        case="node_inherit_from_entry_removed", context=PROFILE_CONTEXT.name, reason=NO_INHERITED_GENERIC_REASON
    ),
    LeftOutPair(
        case="node_inherit_from_entry_removed", context=TEMPLATE_CONTEXT.name, reason=NO_INHERITED_GENERIC_REASON
    ),
    LeftOutPair(
        case="node_inherit_from_entry_removed",
        context=NO_HUMAN_FRIENDLY_ID_CONTEXT.name,
        reason=NO_INHERITED_GENERIC_REASON,
    ),
    LeftOutPair(
        case="node_inherit_from_entry_removed", context=HIERARCHY_CONTEXT.name, reason=HIERARCHY_INHERITED_AGAIN_REASON
    ),
    LeftOutPair(case="attribute_kind", context=GENERIC_CONTEXT.name, reason=INHERITED_KIND_KEPT_REASON),
    LeftOutPair(case="attribute_parameters", context=GENERIC_CONTEXT.name, reason=INHERITED_KIND_KEPT_REASON),
    LeftOutPair(case="relationship_name", context=GENERIC_CONTEXT.name, reason=INHERITED_RELATIONSHIP_NAME_KEPT_REASON),
]


@dataclass(frozen=True)
class CauseMatrixPair:
    name: str
    case: MatrixCase
    context: MatrixContext

    def schema_file(self) -> SchemaRoot:
        """Return a new schema file of the context with the change of the case."""
        schema_file = MatrixFile(root=self.context.schema_file(), context=self.context)
        self.case.change(schema_file)
        return schema_file.root


def _build_pairs() -> list[CauseMatrixPair]:
    left_out = {(pair.case, pair.context) for pair in LEFT_OUT_PAIRS}
    known = {(case.name, context.name) for case in MATRIX_CASES for context in MATRIX_CONTEXTS}
    if unknown := sorted(left_out - known):
        raise ValueError(f"the pairs left out name no case and context of the matrix: {unknown}")
    return [
        CauseMatrixPair(name=f"{case.name}-{context.name}", case=case, context=context)
        for case in MATRIX_CASES
        for context in MATRIX_CONTEXTS
        if (case.name, context.name) not in left_out
    ]


CAUSE_MATRIX_PAIRS: list[CauseMatrixPair] = _build_pairs()
