import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import pytest
from pydantic import JsonValue

from infrahub.core.constants import HashableModelState, RelationshipCardinality, RelationshipKind
from infrahub.core.schema import (
    AttributeSchema,
    GenericSchema,
    NodeSchema,
    RelationshipSchema,
    SchemaRoot,
)
from infrahub.core.schema.cleared_fields import SchemaFieldClearsReader
from infrahub.core.schema.migrate_entry import ElementMigrateEntry, KindMigrateEntry
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.schema_change.applier import SchemaChangeApplier
from infrahub.core.schema_change.enums import SchemaOperationNodeType, SchemaOperationSection, SchemaOperationType
from infrahub.core.schema_change.operation_builder import (
    LaidOverSchema,
    SchemaOperationBuilder,
    SchemaOperationBuildResult,
)
from infrahub.core.schema_change.operations import SchemaOperation
from infrahub.core.schema_change.schema_processor import SchemaBranchProcessor
from tests.constants import TestKind
from tests.unit.core.schema_change.helpers import (
    SERIAL_NUMBER_REGEX,
    VIRTUAL_INTERFACE_MEMBERS_RELATIONSHIP,
    EquivalenceCase,
    assert_same_load_result,
    base_generic_definition,
    base_node_definition,
    build_base_schema_root,
    build_direct_load_result,
    build_operations,
    describe_operation,
    node_file_payload,
    schema_element_id,
    schema_file_with_nulls,
    validate_candidate_schema,
)

CONNECTOR_KIND = "TestingConnector"
CABLE_KIND = "TestingCable"
TICKET_KIND = "TestingTicket"

NEW_NODE_ID = "1f0a3d52-7c4b-4e2a-9b1d-000000000001"
NEW_NODE_ATTRIBUTE_ID = "1f0a3d52-7c4b-4e2a-9b1d-000000000002"
NEW_DEVICE_ATTRIBUTE_ID = "1f0a3d52-7c4b-4e2a-9b1d-000000000003"
NEW_NODE_NUMBER_POOL_ID = "1f0a3d52-7c4b-4e2a-9b1d-000000000004"
NEW_DEVICE_NUMBER_POOL_ID = "1f0a3d52-7c4b-4e2a-9b1d-000000000005"

OperationTarget = tuple[
    SchemaOperationType,
    str,
    SchemaOperationNodeType | None,
    SchemaOperationSection | None,
    str | None,
    str | None,
]


def _build(*, branch_schema: SchemaBranch, schema_root: SchemaRoot) -> SchemaOperationBuildResult:
    return build_operations(branch_schema=branch_schema, schema_root=schema_root, default_branch_schema=branch_schema)


def _target(operation: SchemaOperation) -> OperationTarget:
    return (
        operation.operation_type,
        operation.kind,
        operation.node_type,
        operation.section,
        operation.element_name,
        operation.property_name,
    )


def _held_instance_values(value: JsonValue, location: str = "value") -> list[str]:
    """Return the location of every `id` or `number_pool_id` key with a value, at any depth."""
    found: list[str] = []
    if isinstance(value, dict):
        for key, item in value.items():
            if key in {"id", "number_pool_id"} and item is not None:
                found.append(f"{location}.{key}")
            found.extend(_held_instance_values(item, f"{location}.{key}"))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            found.extend(_held_instance_values(item, f"{location}[{index}]"))
    return found


def _add_attribute_to_generic(_: SchemaBranch) -> SchemaRoot:
    interface = base_generic_definition(TestKind.INTERFACE)
    interface.attributes.append(AttributeSchema(name="mtu", kind="Number", optional=True))
    return SchemaRoot(generics=[interface])


def _rename_attribute_on_generic(schema: SchemaBranch) -> SchemaRoot:
    interface = base_generic_definition(TestKind.INTERFACE)
    enabled = interface.get_attribute(name="enabled")
    enabled.id = schema_element_id(schema, TestKind.INTERFACE, "enabled")
    enabled.name = "admin_enabled"
    return SchemaRoot(generics=[interface])


def _file_with_every_operation_type(schema: SchemaBranch, *, reverse: bool) -> SchemaRoot:
    """Remove a kind and one of its attributes, add a generic and a node, and remove, add, change and rename attributes of other kinds."""
    tag = base_node_definition(TestKind.TAG)
    tag.state = HashableModelState.ABSENT
    tag.get_attribute(name="description").state = HashableModelState.ABSENT
    connector = GenericSchema(
        name="Connector",
        namespace="Testing",
        label="Connector",
        attributes=[AttributeSchema(name="gender", kind="Text", optional=True)],
    )
    cable = NodeSchema(
        name="Cable",
        namespace="Testing",
        label="Cable",
        inherit_from=[CONNECTOR_KIND],
        attributes=[AttributeSchema(name="length", kind="Number", optional=True)],
    )
    device = base_node_definition(TestKind.DEVICE)
    device.get_attribute(name="weight").state = HashableModelState.ABSENT
    device.attributes.append(AttributeSchema(name="serial", kind="Text", optional=True))
    device.get_attribute(name="manufacturer").label = "Maker"
    height = device.get_attribute(name="height")
    height.id = schema_element_id(schema, TestKind.DEVICE, "height")
    height.name = "rack_units"
    sfp = base_node_definition(TestKind.SFP)
    sfp.label = "Transceiver"

    nodes = [tag, cable, device, sfp]
    if reverse:
        nodes.reverse()
        device.attributes.reverse()
    return SchemaRoot(generics=[connector], nodes=nodes)


def _file_with_every_operation_type_in_order(schema: SchemaBranch) -> SchemaRoot:
    return _file_with_every_operation_type(schema, reverse=False)


def test_a_file_that_changes_nothing_gives_no_operation(equivalence_base_schema: SchemaBranch) -> None:
    result = _build(branch_schema=equivalence_base_schema, schema_root=build_base_schema_root())

    assert result.operations == []


def test_an_attribute_added_to_a_generic_gives_one_operation_on_the_generic_only(
    equivalence_base_schema: SchemaBranch,
) -> None:
    result = _build(
        branch_schema=equivalence_base_schema, schema_root=_add_attribute_to_generic(equivalence_base_schema)
    )

    assert [_target(operation) for operation in result.operations] == [
        (SchemaOperationType.ELEMENT_ADD, TestKind.INTERFACE, None, SchemaOperationSection.ATTRIBUTES, "mtu", None)
    ]
    added = result.operations[0].value
    assert isinstance(added, dict)
    assert (added["name"], added["kind"], added["optional"]) == ("mtu", "Number", True)


def test_building_the_operations_processes_the_laid_over_copy_and_leaves_the_branch_schema_unchanged(
    equivalence_base_schema: SchemaBranch,
) -> None:
    branch_hash = equivalence_base_schema.get_hash()
    laid_over = LaidOverSchema.lay_over(
        branch_schema=equivalence_base_schema, schema_root=_add_attribute_to_generic(equivalence_base_schema)
    )

    result = SchemaOperationBuilder().build(
        laid_over=laid_over, default_branch_schema=equivalence_base_schema, cleared=frozenset()
    )

    assert result.direct_load_schema is laid_over.schema
    assert laid_over.schema.get(name=TestKind.INTERFACE, duplicate=False).get_attribute_or_none(name="mtu") is not None
    assert (
        equivalence_base_schema.get(name=TestKind.INTERFACE, duplicate=False).get_attribute_or_none(name="mtu") is None
    )
    assert equivalence_base_schema.get_hash() == branch_hash


def test_building_the_operations_of_a_processed_laid_over_schema_raises_an_error(
    equivalence_base_schema: SchemaBranch,
) -> None:
    laid_over = LaidOverSchema.lay_over(
        branch_schema=equivalence_base_schema, schema_root=_add_attribute_to_generic(equivalence_base_schema)
    )
    laid_over.schema.process(default_branch_schema=equivalence_base_schema)

    with pytest.raises(ValueError, match="already been processed"):
        SchemaOperationBuilder().build(
            laid_over=laid_over, default_branch_schema=equivalence_base_schema, cleared=frozenset()
        )


def test_storing_a_kind_after_processing_the_laid_over_schema_still_raises_an_error(
    equivalence_base_schema: SchemaBranch,
) -> None:
    laid_over = LaidOverSchema.lay_over(
        branch_schema=equivalence_base_schema, schema_root=_add_attribute_to_generic(equivalence_base_schema)
    )
    laid_over.schema.process(default_branch_schema=equivalence_base_schema)
    laid_over.schema.set(name=TestKind.INTERFACE, schema=laid_over.schema.get(name=TestKind.INTERFACE))

    with pytest.raises(ValueError, match="already been processed"):
        SchemaOperationBuilder().build(
            laid_over=laid_over, default_branch_schema=equivalence_base_schema, cleared=frozenset()
        )


def test_an_empty_file_laid_over_a_processed_schema_gives_no_operation(equivalence_base_schema: SchemaBranch) -> None:
    assert equivalence_base_schema.is_processed

    result = _build(branch_schema=equivalence_base_schema, schema_root=SchemaRoot())

    assert result.operations == []


def test_turning_on_generate_profile_gives_no_operation_on_a_profile_kind(
    equivalence_base_schema: SchemaBranch,
) -> None:
    tag = base_node_definition(TestKind.TAG)
    tag.generate_profile = True

    result = _build(branch_schema=equivalence_base_schema, schema_root=SchemaRoot(nodes=[tag]))

    assert [describe_operation(operation) for operation in result.operations] == [
        describe_operation(
            SchemaOperation(
                operation_type=SchemaOperationType.NODE_PROPERTY,
                kind=TestKind.TAG,
                property_name="generate_profile",
                value=True,
                previous_value=False,
            )
        )
    ]


def test_a_unique_attribute_gives_no_operation_on_the_identifiers_that_processing_calculated(
    equivalence_base_schema: SchemaBranch,
) -> None:
    interface = base_generic_definition(TestKind.INTERFACE)
    interface.uniqueness_constraints = None
    interface.get_attribute(name="name").unique = True

    result = _build(branch_schema=equivalence_base_schema, schema_root=SchemaRoot(generics=[interface]))

    processed_interface = result.direct_load_schema.get(name=TestKind.INTERFACE, duplicate=False)
    assert processed_interface.human_friendly_id == ["name__value"]
    assert processed_interface.uniqueness_constraints == [["device", "name__value"], ["name__value"]]
    assert [describe_operation(operation) for operation in result.operations] == [
        describe_operation(
            SchemaOperation(
                operation_type=SchemaOperationType.ELEMENT_PROPERTY,
                kind=TestKind.INTERFACE,
                section=SchemaOperationSection.ATTRIBUTES,
                element_name="name",
                property_name="unique",
                value=True,
                previous_value=False,
            )
        )
    ]


def test_a_human_friendly_id_written_in_the_file_gives_an_operation(equivalence_base_schema: SchemaBranch) -> None:
    interface = base_generic_definition(TestKind.INTERFACE)
    interface.uniqueness_constraints = None
    interface.get_attribute(name="name").unique = True
    interface.human_friendly_id = ["name__value"]

    result = _build(branch_schema=equivalence_base_schema, schema_root=SchemaRoot(generics=[interface]))

    expected = [
        SchemaOperation(
            operation_type=SchemaOperationType.NODE_PROPERTY,
            kind=TestKind.INTERFACE,
            property_name="human_friendly_id",
            value=["name__value"],
            previous_value=None,
        ),
        SchemaOperation(
            operation_type=SchemaOperationType.ELEMENT_PROPERTY,
            kind=TestKind.INTERFACE,
            section=SchemaOperationSection.ATTRIBUTES,
            element_name="name",
            property_name="unique",
            value=True,
            previous_value=False,
        ),
    ]
    assert len(result.operations) == len(expected)
    assert {operation.property_name: describe_operation(operation) for operation in result.operations} == {
        operation.property_name: describe_operation(operation) for operation in expected
    }


def test_a_rename_by_id_names_the_element_by_its_name_before_the_load(equivalence_base_schema: SchemaBranch) -> None:
    device = base_node_definition(TestKind.DEVICE)
    weight = device.get_attribute(name="weight")
    weight.id = schema_element_id(equivalence_base_schema, TestKind.DEVICE, "weight")
    weight.name = "mass"

    result = _build(branch_schema=equivalence_base_schema, schema_root=SchemaRoot(nodes=[device]))

    assert [describe_operation(operation) for operation in result.operations] == [
        describe_operation(
            SchemaOperation(
                operation_type=SchemaOperationType.ELEMENT_PROPERTY,
                kind=TestKind.DEVICE,
                section=SchemaOperationSection.ATTRIBUTES,
                element_name="weight",
                property_name="name",
                value="mass",
                previous_value="weight",
            )
        )
    ]


def test_a_kind_renamed_in_its_name_and_its_namespace_gives_one_rename_operation(
    equivalence_base_schema: SchemaBranch,
) -> None:
    tag = base_node_definition(TestKind.TAG)
    tag.id = schema_element_id(equivalence_base_schema, TestKind.TAG)
    tag.name = "Sfp"
    tag.namespace = "Optics"

    result = _build(branch_schema=equivalence_base_schema, schema_root=SchemaRoot(nodes=[tag]))

    assert [describe_operation(operation) for operation in result.operations] == [
        describe_operation(
            SchemaOperation(
                operation_type=SchemaOperationType.NODE_RENAME,
                kind=TestKind.TAG,
                value={"name": "Sfp", "namespace": "Optics"},
                previous_value={"name": "Tag", "namespace": "Testing"},
            )
        )
    ]


def test_no_operation_holds_an_id_or_a_number_pool_id(equivalence_base_schema: SchemaBranch) -> None:
    ticket = NodeSchema(
        id=NEW_NODE_ID,
        name="Ticket",
        namespace="Testing",
        label="Ticket",
        attributes=[
            AttributeSchema(
                id=NEW_NODE_ATTRIBUTE_ID,
                name="number",
                kind="NumberPool",
                read_only=True,
                parameters={"start_range": 1, "end_range": 100, "number_pool_id": NEW_NODE_NUMBER_POOL_ID},
            )
        ],
    )
    device = base_node_definition(TestKind.DEVICE)
    device.attributes.append(
        AttributeSchema(
            id=NEW_DEVICE_ATTRIBUTE_ID,
            name="ticket_number",
            kind="NumberPool",
            read_only=True,
            parameters={"start_range": 1, "end_range": 50, "number_pool_id": NEW_DEVICE_NUMBER_POOL_ID},
        )
    )

    result = _build(branch_schema=equivalence_base_schema, schema_root=SchemaRoot(nodes=[ticket, device]))

    assert [_target(operation) for operation in result.operations] == [
        (
            SchemaOperationType.ELEMENT_ADD,
            TestKind.DEVICE,
            None,
            SchemaOperationSection.ATTRIBUTES,
            "ticket_number",
            None,
        ),
        (SchemaOperationType.NODE_ADD, TICKET_KIND, SchemaOperationNodeType.NODE, None, None, None),
    ]
    assert [_held_instance_values(operation.value) for operation in result.operations] == [[], []]
    dumped = json.dumps([operation.model_dump(mode="json", exclude_unset=True) for operation in result.operations])
    for instance_value in (
        NEW_NODE_ID,
        NEW_NODE_ATTRIBUTE_ID,
        NEW_DEVICE_ATTRIBUTE_ID,
        NEW_NODE_NUMBER_POOL_ID,
        NEW_DEVICE_NUMBER_POOL_ID,
    ):
        assert instance_value not in dumped


def test_an_added_relationship_holds_the_identifier_that_processing_generated(
    equivalence_base_schema: SchemaBranch,
) -> None:
    """The identifier names the edges of the relationship, so a later rename of its kind or of its peer keeps it."""
    ticket = NodeSchema(
        name="Ticket",
        namespace="Testing",
        label="Ticket",
        relationships=[RelationshipSchema(name="devices", peer=TestKind.DEVICE, cardinality="many", optional=True)],
    )
    device = base_node_definition(TestKind.DEVICE)
    device.relationships.append(
        RelationshipSchema(name="markers", peer=TestKind.TAG, cardinality="many", optional=True)
    )

    result = _build(branch_schema=equivalence_base_schema, schema_root=SchemaRoot(nodes=[ticket, device]))

    added_device_relationship, added_ticket = result.operations
    assert isinstance(added_device_relationship.value, dict)
    assert isinstance(added_ticket.value, dict)
    ticket_relationships = added_ticket.value["relationships"]
    assert isinstance(ticket_relationships, list)
    assert [
        (added_device_relationship.element_name, added_device_relationship.value.get("identifier")),
        *(
            (relationship.get("name"), relationship.get("identifier"))
            for relationship in ticket_relationships
            if isinstance(relationship, dict)
        ),
    ] == [("markers", "testingdevice__testingtag"), ("devices", "testingdevice__testingticket")]


def test_an_added_element_whose_file_sets_no_identifier_and_no_order_weight_holds_those_that_processing_gave_it(
    equivalence_base_schema: SchemaBranch,
) -> None:
    """A file can set a property to null, which processing treats as missing."""
    device = base_node_definition(TestKind.DEVICE)
    device.relationships.append(
        RelationshipSchema(name="markers", peer=TestKind.TAG, cardinality="many", optional=True, identifier=None)
    )
    device.attributes.append(AttributeSchema(name="serial", kind="Text", optional=True, order_weight=None))

    result = _build(branch_schema=equivalence_base_schema, schema_root=SchemaRoot(nodes=[device]))

    assert [
        (operation.element_name, operation.value.get("identifier"), operation.value.get("order_weight"))
        for operation in result.operations
        if isinstance(operation.value, dict)
    ] == [("serial", None, 1000), ("markers", "testingdevice__testingtag", 13000)]


DIRECT_LOAD_SCHEMA_CASES: list[EquivalenceCase] = [
    EquivalenceCase(name="add_attribute_to_generic", schema_file=_add_attribute_to_generic),
    EquivalenceCase(name="rename_attribute_on_generic", schema_file=_rename_attribute_on_generic),
    EquivalenceCase(name="file_with_every_operation_type", schema_file=_file_with_every_operation_type_in_order),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in DIRECT_LOAD_SCHEMA_CASES])
def test_the_direct_load_schema_matches_a_direct_load(
    test_case: EquivalenceCase, equivalence_base_schema: SchemaBranch
) -> None:
    expected = build_direct_load_result(
        branch_schema=equivalence_base_schema,
        schema_root=test_case.schema_file(equivalence_base_schema),
        default_branch_schema=equivalence_base_schema,
    )

    result = _build(branch_schema=equivalence_base_schema, schema_root=test_case.schema_file(equivalence_base_schema))

    actual = validate_candidate_schema(
        branch_schema=equivalence_base_schema, candidate_schema=result.direct_load_schema
    )
    assert_same_load_result(expected=expected, actual=actual)


class TestOperationsOfAFileWithEveryOperationType:
    @pytest.fixture(scope="class")
    def build_result(self, equivalence_base_schema: SchemaBranch) -> SchemaOperationBuildResult:
        return _build(
            branch_schema=equivalence_base_schema,
            schema_root=_file_with_every_operation_type(equivalence_base_schema, reverse=False),
        )

    def test_operations_come_in_a_fixed_order_whatever_the_order_of_the_file(
        self, build_result: SchemaOperationBuildResult, equivalence_base_schema: SchemaBranch
    ) -> None:
        reversed_result = _build(
            branch_schema=equivalence_base_schema,
            schema_root=_file_with_every_operation_type(equivalence_base_schema, reverse=True),
        )

        expected: list[OperationTarget] = [
            (
                SchemaOperationType.ELEMENT_REMOVE,
                TestKind.TAG,
                None,
                SchemaOperationSection.ATTRIBUTES,
                "description",
                None,
            ),
            (SchemaOperationType.NODE_REMOVE, TestKind.TAG, None, None, None, None),
            (
                SchemaOperationType.ELEMENT_REMOVE,
                TestKind.DEVICE,
                None,
                SchemaOperationSection.ATTRIBUTES,
                "weight",
                None,
            ),
            (
                SchemaOperationType.ELEMENT_PROPERTY,
                TestKind.DEVICE,
                None,
                SchemaOperationSection.ATTRIBUTES,
                "manufacturer",
                "label",
            ),
            (
                SchemaOperationType.ELEMENT_PROPERTY,
                TestKind.DEVICE,
                None,
                SchemaOperationSection.ATTRIBUTES,
                "height",
                "name",
            ),
            (SchemaOperationType.ELEMENT_ADD, TestKind.DEVICE, None, SchemaOperationSection.ATTRIBUTES, "serial", None),
            (SchemaOperationType.NODE_PROPERTY, TestKind.SFP, None, None, None, "label"),
            (SchemaOperationType.NODE_ADD, CONNECTOR_KIND, SchemaOperationNodeType.GENERIC, None, None, None),
            (SchemaOperationType.NODE_ADD, CABLE_KIND, SchemaOperationNodeType.NODE, None, None, None),
        ]
        assert [_target(operation) for operation in build_result.operations] == expected
        assert [_target(operation) for operation in reversed_result.operations] == expected

    def test_operations_survive_a_json_round_trip(
        self, build_result: SchemaOperationBuildResult, equivalence_base_schema: SchemaBranch
    ) -> None:
        dumped = json.dumps(
            [operation.model_dump(mode="json", exclude_unset=True) for operation in build_result.operations]
        )
        loaded = [SchemaOperation.model_validate(item) for item in json.loads(dumped)]

        assert [describe_operation(operation) for operation in loaded] == [
            describe_operation(operation) for operation in build_result.operations
        ]
        applier = SchemaChangeApplier(processor=SchemaBranchProcessor())
        from_built = applier.apply(
            target_schema=equivalence_base_schema,
            operations=build_result.operations,
            default_branch_schema=equivalence_base_schema,
        ).schema
        from_loaded = applier.apply(
            target_schema=equivalence_base_schema, operations=loaded, default_branch_schema=equivalence_base_schema
        ).schema
        assert from_loaded.get_hash() == from_built.get_hash()
        assert from_loaded.to_dict() == from_built.to_dict()


def _build_with_nulls(*, branch_schema: SchemaBranch, payload: dict[str, Any]) -> SchemaOperationBuildResult:
    schema_root, clears = schema_file_with_nulls(payload)
    return build_operations(
        branch_schema=branch_schema, schema_root=schema_root, default_branch_schema=branch_schema, clears=clears
    )


def _attribute_set_to_none(kind: str, element_name: str, property_name: str) -> tuple[object, ...]:
    return (
        SchemaOperationType.ELEMENT_PROPERTY,
        kind,
        SchemaOperationSection.ATTRIBUTES,
        element_name,
        property_name,
        None,
    )


def _set_value(operation: SchemaOperation) -> tuple[object, ...]:
    return (
        operation.operation_type,
        operation.kind,
        operation.section,
        operation.element_name,
        operation.property_name,
        operation.value,
    )


@dataclass(frozen=True)
class NullOperationCase:
    name: str
    payload: dict[str, Any]
    expected: list[tuple[object, ...]]


NULL_OPERATION_CASES = [
    NullOperationCase(
        name="number_parameter",
        payload=node_file_payload(
            TestKind.DEVICE, attributes=[{"name": "weight", "kind": "Number", "parameters": {"max_value": None}}]
        ),
        expected=[_attribute_set_to_none(TestKind.DEVICE, "weight", "parameters.max_value")],
    ),
    NullOperationCase(
        name="default_value",
        payload=node_file_payload(
            TestKind.DEVICE, attributes=[{"name": "height", "kind": "Number", "default_value": None}]
        ),
        expected=[_attribute_set_to_none(TestKind.DEVICE, "height", "default_value")],
    ),
    NullOperationCase(
        name="computed_attribute",
        payload=node_file_payload(
            TestKind.DEVICE,
            attributes=[{"name": "part_number", "kind": "Text", "read_only": False, "computed_attribute": None}],
        ),
        expected=[
            _attribute_set_to_none(TestKind.DEVICE, "part_number", "computed_attribute"),
            (
                SchemaOperationType.ELEMENT_PROPERTY,
                TestKind.DEVICE,
                SchemaOperationSection.ATTRIBUTES,
                "part_number",
                "read_only",
                False,
            ),
        ],
    ),
    NullOperationCase(
        name="enum",
        payload=node_file_payload(TestKind.DEVICE, attributes=[{"name": "airflow", "kind": "Text", "enum": None}]),
        expected=[_attribute_set_to_none(TestKind.DEVICE, "airflow", "enum")],
    ),
    NullOperationCase(
        name="common_parent",
        payload=node_file_payload(
            TestKind.VIRTUAL_INTERFACE,
            relationships=[
                {
                    "name": VIRTUAL_INTERFACE_MEMBERS_RELATIONSHIP,
                    "peer": TestKind.PHYSICAL_INTERFACE,
                    "kind": "Component",
                    "cardinality": "many",
                    "common_parent": None,
                }
            ],
        ),
        expected=[
            (
                SchemaOperationType.ELEMENT_PROPERTY,
                TestKind.VIRTUAL_INTERFACE,
                SchemaOperationSection.RELATIONSHIPS,
                VIRTUAL_INTERFACE_MEMBERS_RELATIONSHIP,
                "common_parent",
                None,
            )
        ],
    ),
    NullOperationCase(
        name="parameters",
        payload=node_file_payload(
            TestKind.DEVICE, attributes=[{"name": "manufacturer", "kind": "Text", "parameters": None}]
        ),
        expected=[
            _attribute_set_to_none(TestKind.DEVICE, "manufacturer", property_name)
            for property_name in (
                "max_length",
                "min_length",
                "parameters.max_length",
                "parameters.min_length",
                "parameters.regex",
                "regex",
            )
        ],
    ),
    NullOperationCase(
        name="field_that_was_never_set",
        payload=node_file_payload(
            TestKind.DEVICE, attributes=[{"name": "name", "kind": "Text", "default_value": None}]
        ),
        expected=[],
    ),
]


def test_a_null_on_a_parameter_sets_it_and_its_deprecated_field_to_none(
    clearable_values_schema: SchemaBranch,
) -> None:
    result = _build_with_nulls(
        branch_schema=clearable_values_schema,
        payload=node_file_payload(
            TestKind.SFP, attributes=[{"name": "serial_number", "kind": "Text", "parameters": {"regex": None}}]
        ),
    )

    assert [describe_operation(operation) for operation in result.operations] == [
        describe_operation(
            SchemaOperation(
                operation_type=SchemaOperationType.ELEMENT_PROPERTY,
                kind=TestKind.SFP,
                section=SchemaOperationSection.ATTRIBUTES,
                element_name="serial_number",
                property_name=property_name,
                value=None,
                previous_value=SERIAL_NUMBER_REGEX,
            )
        )
        for property_name in ("parameters.regex", "regex")
    ]


def test_a_null_on_an_attribute_renamed_by_id_in_the_same_load_gives_the_rename_and_the_clear(
    clearable_values_schema: SchemaBranch,
) -> None:
    attribute_id = schema_element_id(clearable_values_schema, TestKind.DEVICE, "manufacturer")
    payload = node_file_payload(
        TestKind.DEVICE,
        attributes=[{"id": attribute_id, "name": "maker", "kind": "Text", "parameters": {"regex": None}}],
    )

    result = _build_with_nulls(branch_schema=clearable_values_schema, payload=payload)

    assert [describe_operation(operation) for operation in result.operations] == [
        describe_operation(
            SchemaOperation(
                operation_type=SchemaOperationType.ELEMENT_PROPERTY,
                kind=TestKind.DEVICE,
                section=SchemaOperationSection.ATTRIBUTES,
                element_name="manufacturer",
                property_name=property_name,
                value=value,
                previous_value=previous_value,
            )
        )
        for property_name, value, previous_value in (
            ("parameters.regex", None, "^[A-Z]"),
            ("regex", None, "^[A-Z]"),
            ("name", "maker", "manufacturer"),
        )
    ]


@pytest.mark.parametrize("test_case", NULL_OPERATION_CASES, ids=lambda case: case.name)
def test_a_null_on_a_field_with_a_value_gives_an_operation_that_sets_it_to_none(
    clearable_values_schema: SchemaBranch, test_case: NullOperationCase
) -> None:
    result = _build_with_nulls(branch_schema=clearable_values_schema, payload=test_case.payload)

    assert [_set_value(operation) for operation in result.operations] == test_case.expected
    assert all(operation.previous_value is not None for operation in result.operations if operation.value is None)


def test_an_attribute_loaded_without_its_optional_key_keeps_its_stored_value(
    clearable_values_schema: SchemaBranch,
) -> None:
    payload = node_file_payload(TestKind.SFP, attributes=[{"name": "part_number", "kind": "Text"}])
    # The load API parses the file with the model defaults, which state `optional: false`.
    parsed_payload = node_file_payload(
        TestKind.SFP, attributes=[{"name": "part_number", "kind": "Text", "optional": False}]
    )

    result = build_operations(
        branch_schema=clearable_values_schema,
        schema_root=SchemaRoot.model_validate(parsed_payload),
        default_branch_schema=clearable_values_schema,
        clears=SchemaFieldClearsReader().read(payloads=[payload]),
    )

    assert result.operations == []


STORED_DEVICE_MIGRATE = [KindMigrateEntry(name="Router")]
STORED_INTERFACE_MIGRATE = [KindMigrateEntry(namespace="Dcim")]
STORED_NAME_MIGRATE = [ElementMigrateEntry(name="hostname")]
STORED_MEMBERS_MIGRATE = [ElementMigrateEntry(name="interfaces")]


@pytest.fixture(scope="module")
def migrate_entries_schema(equivalence_base_schema: SchemaBranch) -> SchemaBranch:
    """The base schema with previous names stored on a node, a generic, an attribute and a relationship.

    Built once for the module, so no test may change it.
    """
    interface = base_generic_definition(TestKind.INTERFACE)
    interface.migrate = list(STORED_INTERFACE_MIGRATE)
    device = base_node_definition(TestKind.DEVICE)
    device.migrate = list(STORED_DEVICE_MIGRATE)
    device.get_attribute(name="name").migrate = list(STORED_NAME_MIGRATE)
    virtual_interface = base_node_definition(TestKind.VIRTUAL_INTERFACE)
    virtual_interface.relationships.append(
        RelationshipSchema(
            name=VIRTUAL_INTERFACE_MEMBERS_RELATIONSHIP,
            peer=TestKind.PHYSICAL_INTERFACE,
            kind=RelationshipKind.COMPONENT,
            cardinality=RelationshipCardinality.MANY,
            optional=True,
            migrate=list(STORED_MEMBERS_MIGRATE),
        )
    )
    schema = equivalence_base_schema.duplicate()
    schema.load_schema(schema=SchemaRoot(generics=[interface], nodes=[device, virtual_interface]))
    schema.process()
    return schema


def _generic_file_payload(kind: str, **fields: Any) -> dict[str, Any]:
    generic: dict[str, Any] = base_generic_definition(kind).model_dump(
        mode="json", exclude_unset=True, exclude={"attributes", "relationships"}
    )
    generic.update(fields)
    generic["attributes"] = []
    generic["relationships"] = []
    return {"version": "1.0", "generics": [generic]}


def _members_payload(migrate: JsonValue) -> dict[str, Any]:
    return node_file_payload(
        TestKind.VIRTUAL_INTERFACE,
        relationships=[
            {
                "name": VIRTUAL_INTERFACE_MEMBERS_RELATIONSHIP,
                "peer": TestKind.PHYSICAL_INTERFACE,
                "kind": "Component",
                "cardinality": "many",
                "migrate": migrate,
            }
        ],
    )


@dataclass(frozen=True)
class MigrateOperationCase:
    name: str
    payload: Callable[[JsonValue], dict[str, Any]]
    expected: SchemaOperation
    entries: JsonValue
    """A list that differs from the stored list."""

    changed_value: JsonValue
    """The stored value of `entries`."""


MIGRATE_CLEAR_CASES = [
    MigrateOperationCase(
        name="node",
        payload=lambda migrate: node_file_payload(TestKind.DEVICE, migrate=migrate),
        expected=SchemaOperation(
            operation_type=SchemaOperationType.NODE_PROPERTY,
            kind=TestKind.DEVICE,
            property_name="migrate",
            value=None,
            previous_value=[{"name": "Router", "namespace": None}],
        ),
        entries=[{"name": "Legacy"}],
        changed_value=[{"name": "Legacy", "namespace": None}],
    ),
    MigrateOperationCase(
        name="generic",
        payload=lambda migrate: _generic_file_payload(TestKind.INTERFACE, migrate=migrate),
        expected=SchemaOperation(
            operation_type=SchemaOperationType.NODE_PROPERTY,
            kind=TestKind.INTERFACE,
            property_name="migrate",
            value=None,
            previous_value=[{"name": None, "namespace": "Dcim"}],
        ),
        entries=[{"name": "Legacy"}],
        changed_value=[{"name": "Legacy", "namespace": None}],
    ),
    MigrateOperationCase(
        name="attribute",
        payload=lambda migrate: node_file_payload(
            TestKind.DEVICE, attributes=[{"name": "name", "kind": "Text", "unique": True, "migrate": migrate}]
        ),
        expected=SchemaOperation(
            operation_type=SchemaOperationType.ELEMENT_PROPERTY,
            kind=TestKind.DEVICE,
            section=SchemaOperationSection.ATTRIBUTES,
            element_name="name",
            property_name="migrate",
            value=None,
            previous_value=[{"name": "hostname"}],
        ),
        entries=[{"name": "legacy"}],
        changed_value=[{"name": "legacy"}],
    ),
    MigrateOperationCase(
        name="relationship",
        payload=_members_payload,
        expected=SchemaOperation(
            operation_type=SchemaOperationType.ELEMENT_PROPERTY,
            kind=TestKind.VIRTUAL_INTERFACE,
            section=SchemaOperationSection.RELATIONSHIPS,
            element_name=VIRTUAL_INTERFACE_MEMBERS_RELATIONSHIP,
            property_name="migrate",
            value=None,
            previous_value=[{"name": "interfaces"}],
        ),
        entries=[{"name": "legacy"}],
        changed_value=[{"name": "legacy"}],
    ),
]


@pytest.mark.parametrize("migrate", [pytest.param(None, id="null"), pytest.param([], id="empty_list")])
@pytest.mark.parametrize("test_case", MIGRATE_CLEAR_CASES, ids=lambda case: case.name)
def test_a_cleared_migrate_gives_one_operation_that_sets_it_to_none(
    migrate_entries_schema: SchemaBranch, test_case: MigrateOperationCase, migrate: JsonValue
) -> None:
    result = _build_with_nulls(branch_schema=migrate_entries_schema, payload=test_case.payload(migrate))

    assert [describe_operation(operation) for operation in result.operations] == [
        describe_operation(test_case.expected)
    ]


@pytest.mark.parametrize("test_case", MIGRATE_CLEAR_CASES, ids=lambda case: case.name)
def test_a_changed_migrate_list_gives_one_operation_and_no_migration_or_constraint_check(
    migrate_entries_schema: SchemaBranch, test_case: MigrateOperationCase
) -> None:
    result = _build_with_nulls(branch_schema=migrate_entries_schema, payload=test_case.payload(test_case.entries))

    assert [describe_operation(operation) for operation in result.operations] == [
        describe_operation(test_case.expected.model_copy(update={"value": test_case.changed_value}))
    ]
    validation = validate_candidate_schema(
        branch_schema=migrate_entries_schema, candidate_schema=result.direct_load_schema
    ).validation
    assert validation.migrations == []
    assert validation.constraints == []
