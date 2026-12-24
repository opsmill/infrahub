from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.schema_change.applier import SchemaChangeApplier
from infrahub.core.schema_change.enums import (
    SchemaChangeInvalidOperationReason,
    SchemaOperationNodeType,
    SchemaOperationSection,
    SchemaOperationType,
)
from infrahub.core.schema_change.models import StagedOperationProblem
from infrahub.core.schema_change.operations import SchemaOperation
from infrahub.core.schema_change.schema_processor import SchemaBranchProcessor
from infrahub.core.schema_change.staging.operation_checker import StagedOperationCheck, StagedOperationChecker
from tests.constants import TestKind
from tests.unit.core.schema_change.helpers import schema_content_hashes

if TYPE_CHECKING:
    from collections.abc import Sequence

    from pydantic import JsonValue

ATTRIBUTES = SchemaOperationSection.ATTRIBUTES
RELATIONSHIPS = SchemaOperationSection.RELATIONSHIPS
MISSING_KIND = "TestingMissing"

ADD_SERIAL = SchemaOperation(
    operation_type=SchemaOperationType.ELEMENT_ADD,
    kind=TestKind.DEVICE,
    section=ATTRIBUTES,
    element_name="serial",
    value={"name": "serial", "kind": "Text", "optional": True, "label": "Serial"},
)
RELABEL_SERIAL = SchemaOperation(
    operation_type=SchemaOperationType.ELEMENT_PROPERTY,
    kind=TestKind.DEVICE,
    section=ATTRIBUTES,
    element_name="serial",
    property_name="label",
    value="Serial number",
    previous_value="Serial",
)
RELABEL_TAG = SchemaOperation(
    operation_type=SchemaOperationType.NODE_PROPERTY,
    kind=TestKind.TAG,
    property_name="label",
    value="Label",
    previous_value="Tag",
)
DESCRIBE_SFP = SchemaOperation(
    operation_type=SchemaOperationType.NODE_PROPERTY,
    kind=TestKind.SFP,
    property_name="description",
    value="A pluggable transceiver",
    previous_value=None,
)


def device_element_property(
    *, section: SchemaOperationSection, name: str, property_name: str, value: JsonValue, previous: JsonValue
) -> SchemaOperation:
    return SchemaOperation(
        operation_type=SchemaOperationType.ELEMENT_PROPERTY,
        kind=TestKind.DEVICE,
        section=section,
        element_name=name,
        property_name=property_name,
        value=value,
        previous_value=previous,
    )


def rename_kind(*, kind: str, name: str, previous_name: str, namespace: str = "Testing") -> SchemaOperation:
    return SchemaOperation(
        operation_type=SchemaOperationType.NODE_RENAME,
        kind=kind,
        value={"name": name, "namespace": namespace},
        previous_value={"name": previous_name, "namespace": "Testing"},
    )


def build_checker() -> StagedOperationChecker:
    return StagedOperationChecker(applier=SchemaChangeApplier(processor=SchemaBranchProcessor()))


def schema_with(*, schema: SchemaBranch, operations: Sequence[SchemaOperation]) -> SchemaBranch:
    """Return the schema that a branch holds after these operations were applied to it."""
    applier = SchemaChangeApplier(processor=SchemaBranchProcessor())
    return applier.apply(target_schema=schema, operations=operations, default_branch_schema=schema).schema


def check(*, schema: SchemaBranch, operations: Sequence[SchemaOperation]) -> StagedOperationCheck:
    return build_checker().check(branch_schema=schema, default_branch_schema=schema, operations=operations)


def assert_no_problem(result: StagedOperationCheck) -> None:
    assert (result.problems, result.schema_error) == ((), None)
    assert result.schema is not None


def removed(position: int) -> StagedOperationProblem:
    return StagedOperationProblem(
        position=position, reason=SchemaChangeInvalidOperationReason.ELEMENT_REMOVED, current_value=None
    )


def changed(position: int, current_value: JsonValue) -> StagedOperationProblem:
    return StagedOperationProblem(
        position=position, reason=SchemaChangeInvalidOperationReason.VALUE_CHANGED, current_value=current_value
    )


@pytest.fixture(scope="module", autouse=True)
def shared_schema_hashes_before_the_module(equivalence_base_schema: SchemaBranch) -> dict[str, str]:
    return schema_content_hashes(equivalence_base_schema)


@dataclass(frozen=True)
class RemovedTargetCase:
    name: str
    operation: SchemaOperation


REMOVED_TARGET_CASES: list[RemovedTargetCase] = [
    RemovedTargetCase(
        name="property_of_a_kind",
        operation=SchemaOperation(
            operation_type=SchemaOperationType.NODE_PROPERTY,
            kind=MISSING_KIND,
            property_name="label",
            value="Missing",
            previous_value="Gone",
        ),
    ),
    RemovedTargetCase(
        name="removal_of_a_kind",
        operation=SchemaOperation(operation_type=SchemaOperationType.NODE_REMOVE, kind=MISSING_KIND),
    ),
    RemovedTargetCase(
        name="rename_of_a_kind", operation=rename_kind(kind=MISSING_KIND, name="Found", previous_name="Missing")
    ),
    RemovedTargetCase(
        name="removal_of_an_attribute",
        operation=SchemaOperation(
            operation_type=SchemaOperationType.ELEMENT_REMOVE,
            kind=TestKind.DEVICE,
            section=ATTRIBUTES,
            element_name="asset_tag",
        ),
    ),
    RemovedTargetCase(
        name="property_of_an_attribute",
        operation=device_element_property(
            section=ATTRIBUTES,
            name="asset_tag",
            property_name="label",
            value="Asset tag",
            previous="Tag",
        ),
    ),
    RemovedTargetCase(
        name="property_of_a_relationship",
        operation=device_element_property(
            section=RELATIONSHIPS,
            name="rack",
            property_name="label",
            value="Rack",
            previous=None,
        ),
    ),
    RemovedTargetCase(
        name="removal_of_a_relationship",
        operation=SchemaOperation(
            operation_type=SchemaOperationType.ELEMENT_REMOVE,
            kind=TestKind.DEVICE,
            section=RELATIONSHIPS,
            element_name="rack",
        ),
    ),
    RemovedTargetCase(
        name="attribute_added_to_a_kind",
        operation=SchemaOperation(
            operation_type=SchemaOperationType.ELEMENT_ADD,
            kind=MISSING_KIND,
            section=ATTRIBUTES,
            element_name="serial",
            value={"name": "serial", "kind": "Text", "optional": True},
        ),
    ),
    RemovedTargetCase(
        name="relationship_added_to_a_kind",
        operation=SchemaOperation(
            operation_type=SchemaOperationType.ELEMENT_ADD,
            kind=MISSING_KIND,
            section=RELATIONSHIPS,
            element_name="tags",
            value={"name": "tags", "peer": TestKind.TAG, "cardinality": "many", "optional": True},
        ),
    ),
]


@pytest.mark.parametrize("case", REMOVED_TARGET_CASES, ids=lambda case: case.name)
def test_operation_on_what_the_schema_no_longer_has_is_reported_as_removed(
    equivalence_base_schema: SchemaBranch, case: RemovedTargetCase
) -> None:
    result = check(schema=equivalence_base_schema, operations=[DESCRIBE_SFP, case.operation])

    assert result == StagedOperationCheck(problems=(removed(position=1),), schema_error=None, schema=None)


def with_attribute_kind(*, schema: SchemaBranch, kind: str, attribute: str, attribute_kind: str) -> SchemaBranch:
    """Return a copy of the schema with the attribute of another kind, read back as the database stores it."""
    branch_schema = schema.duplicate()
    node = branch_schema.get(name=kind, duplicate=False)
    definition = node.model_dump()
    for attribute_definition in definition["attributes"]:
        if attribute_definition["name"] == attribute:
            attribute_definition["kind"] = attribute_kind
    branch_schema.set(name=kind, schema=type(node).model_validate(definition))
    return branch_schema


@dataclass(frozen=True)
class MissingPropertyCase:
    name: str
    operation: SchemaOperation


MAX_WEIGHT_WITH_PREVIOUS = device_element_property(
    section=ATTRIBUTES, name="weight", property_name="parameters.max_value", value=600, previous=None
)
MISSING_PROPERTY_CASES: list[MissingPropertyCase] = [
    MissingPropertyCase(name="with_a_previous_value", operation=MAX_WEIGHT_WITH_PREVIOUS),
    MissingPropertyCase(
        name="without_a_previous_value",
        operation=SchemaOperation.model_validate(
            MAX_WEIGHT_WITH_PREVIOUS.model_dump(exclude_unset=True, exclude={"previous_value"})
        ),
    ),
]


@pytest.mark.parametrize("case", MISSING_PROPERTY_CASES, ids=lambda case: case.name)
def test_property_that_the_target_no_longer_has_after_a_kind_change_is_reported_as_removed(
    equivalence_base_schema: SchemaBranch, case: MissingPropertyCase
) -> None:
    branch_schema = with_attribute_kind(
        schema=equivalence_base_schema, kind=TestKind.DEVICE, attribute="weight", attribute_kind="Text"
    )

    result = check(schema=branch_schema, operations=[DESCRIBE_SFP, case.operation, RELABEL_TAG])

    assert result == StagedOperationCheck(problems=(removed(position=1),), schema_error=None, schema=None)


def test_attribute_property_that_the_branch_changed_is_reported_with_the_value_of_the_branch(
    equivalence_base_schema: SchemaBranch,
) -> None:
    branch_schema = schema_with(
        schema=equivalence_base_schema,
        operations=[
            ADD_SERIAL,
            device_element_property(
                section=ATTRIBUTES, name="serial", property_name="label", value="S/N", previous=None
            ),
        ],
    )

    result = check(schema=branch_schema, operations=[DESCRIBE_SFP, RELABEL_SERIAL])

    assert result == StagedOperationCheck(
        problems=(changed(position=1, current_value="S/N"),), schema_error=None, schema=None
    )


def test_kind_property_that_the_branch_changed_is_reported_with_the_value_of_the_branch(
    equivalence_base_schema: SchemaBranch,
) -> None:
    branch_schema = schema_with(
        schema=equivalence_base_schema,
        operations=[
            SchemaOperation(
                operation_type=SchemaOperationType.NODE_PROPERTY,
                kind=TestKind.TAG,
                property_name="label",
                value="Marker",
                previous_value="Tag",
            )
        ],
    )

    result = check(schema=branch_schema, operations=[RELABEL_TAG])

    assert result == StagedOperationCheck(
        problems=(changed(position=0, current_value="Marker"),), schema_error=None, schema=None
    )


def test_kind_rename_from_another_name_than_the_kind_has_is_reported_with_the_name_of_the_branch(
    equivalence_base_schema: SchemaBranch,
) -> None:
    result = check(
        schema=equivalence_base_schema,
        operations=[rename_kind(kind=TestKind.TAG, name="Label", previous_name="Marker")],
    )

    assert result == StagedOperationCheck(
        problems=(changed(position=0, current_value={"name": "Tag", "namespace": "Testing"}),),
        schema_error=None,
        schema=None,
    )


def test_every_operation_that_no_longer_fits_is_reported_at_its_position(
    equivalence_base_schema: SchemaBranch,
) -> None:
    result = check(
        schema=equivalence_base_schema,
        operations=[
            SchemaOperation(operation_type=SchemaOperationType.NODE_REMOVE, kind=MISSING_KIND),
            DESCRIBE_SFP,
            SchemaOperation(
                operation_type=SchemaOperationType.NODE_PROPERTY,
                kind=TestKind.TAG,
                property_name="label",
                value="Label",
                previous_value="Marker",
            ),
        ],
    )

    assert result == StagedOperationCheck(
        problems=(removed(position=0), changed(position=2, current_value="Tag")), schema_error=None, schema=None
    )


def test_added_kind_that_the_schema_has_is_reported_with_the_definition_of_the_branch(
    equivalence_base_schema: SchemaBranch,
) -> None:
    result = check(
        schema=equivalence_base_schema,
        operations=[
            SchemaOperation(
                operation_type=SchemaOperationType.NODE_ADD,
                kind=TestKind.TAG,
                node_type=SchemaOperationNodeType.NODE,
                value={"name": "Tag", "namespace": "Testing", "attributes": [{"name": "name", "kind": "Text"}]},
            )
        ],
    )

    assert result.schema_error is None
    assert [(problem.position, problem.reason) for problem in result.problems] == [
        (0, SchemaChangeInvalidOperationReason.ELEMENT_EXISTS)
    ]
    definition = result.problems[0].current_value
    assert isinstance(definition, dict)
    # The definition of a kind holds each of its attributes in full, so its keys and its names are compared.
    assert set(definition) == {
        "id",
        "name",
        "namespace",
        "label",
        "default_filter",
        "human_friendly_id",
        "display_label",
        "include_in_menu",
        "order_by",
        "uniqueness_constraints",
        "attributes",
        "generate_profile",
    }
    assert definition["id"] == equivalence_base_schema.get(name=TestKind.TAG, duplicate=False).id
    assert (definition["namespace"], definition["name"], definition["label"]) == ("Testing", "Tag", "Tag")
    attributes = definition["attributes"]
    assert isinstance(attributes, list)
    assert [attribute["name"] for attribute in attributes if isinstance(attribute, dict)] == [
        "name",
        "description",
        "status",
    ]


def test_kind_renamed_to_a_name_that_the_schema_has_is_reported_with_the_definition_of_the_branch(
    equivalence_base_schema: SchemaBranch,
) -> None:
    result = check(
        schema=equivalence_base_schema, operations=[rename_kind(kind=TestKind.TAG, name="Sfp", previous_name="Tag")]
    )

    assert result.schema_error is None
    assert [(problem.position, problem.reason) for problem in result.problems] == [
        (0, SchemaChangeInvalidOperationReason.ELEMENT_EXISTS)
    ]
    definition = result.problems[0].current_value
    assert isinstance(definition, dict)
    # The definition of a kind holds each of its attributes and relationships in full, so its keys are compared.
    assert set(definition) == {
        "id",
        "name",
        "namespace",
        "label",
        "human_friendly_id",
        "include_in_menu",
        "uniqueness_constraints",
        "attributes",
        "relationships",
    }
    assert definition["id"] == equivalence_base_schema.get(name=TestKind.SFP, duplicate=False).id
    assert (definition["namespace"], definition["name"], definition["label"]) == ("Testing", "Sfp", "SFP")


PART_NUMBER_DEFINITION: dict[str, JsonValue] = {
    "state": "present",
    "name": "part_number",
    "kind": "Text",
    "enum": None,
    "computed_attribute": None,
    "choices": None,
    "regex": None,
    "max_length": None,
    "min_length": None,
    "label": "Part Number",
    "description": None,
    "read_only": False,
    "unique": False,
    "optional": True,
    "branch": "aware",
    "order_weight": 6000,
    "ordered": True,
    "default_value": None,
    "inherited": False,
    "allow_override": "any",
    "parameters": {"id": None, "state": "present"},
    "deprecation": None,
    "display": "default",
    "migrate": None,
}
SPARE_SFPS_DEFINITION: dict[str, JsonValue] = {
    "name": "spare_sfps",
    "peer": TestKind.SFP,
    "kind": "Generic",
    "label": "Spare Sfps",
    "identifier": "testingdevice__testingsfp",
    "cardinality": "many",
    "order_weight": 7000,
    "optional": True,
    "branch": "aware",
    "on_delete": "no-action",
}
INTERFACES_DEFINITION: dict[str, JsonValue] = {
    "name": "interfaces",
    "peer": TestKind.INTERFACE,
    "kind": "Component",
    "label": "Interfaces",
    "identifier": "interfaceholder__interfaces",
    "cardinality": "many",
    "order_weight": 1000,
    "optional": True,
    "branch": "aware",
    "inherited": True,
    "on_delete": "cascade",
}
ENABLED_DEFINITION: dict[str, JsonValue] = {
    "name": "enabled",
    "kind": "Boolean",
    "label": "Enabled",
    "optional": True,
    "branch": "aware",
    "order_weight": 2000,
    "default_value": True,
}
RENAME_MANUFACTURER_TO_PART_NUMBER = device_element_property(
    section=ATTRIBUTES, name="manufacturer", property_name="name", value="part_number", previous="manufacturer"
)


@dataclass(frozen=True)
class ExistingElementCase:
    name: str
    operations: tuple[SchemaOperation, ...]
    """The operations that follow an unrelated first operation; the first of them is the one that is reported."""
    section: SchemaOperationSection
    definition: dict[str, JsonValue]
    """The definition of the branch, without the ID that the schema gives the element."""
    kind: str = TestKind.DEVICE
    """The kind that holds the element on the branch."""


EXISTING_ELEMENT_CASES: list[ExistingElementCase] = [
    ExistingElementCase(
        name="added_attribute",
        operations=(
            SchemaOperation(
                operation_type=SchemaOperationType.ELEMENT_ADD,
                kind=TestKind.DEVICE,
                section=ATTRIBUTES,
                element_name="part_number",
                value={"name": "part_number", "kind": "Number"},
            ),
        ),
        section=ATTRIBUTES,
        definition=PART_NUMBER_DEFINITION,
    ),
    ExistingElementCase(
        name="added_relationship",
        operations=(
            SchemaOperation(
                operation_type=SchemaOperationType.ELEMENT_ADD,
                kind=TestKind.DEVICE,
                section=RELATIONSHIPS,
                element_name="spare_sfps",
                value={"name": "spare_sfps", "peer": TestKind.TAG, "cardinality": "one"},
            ),
        ),
        section=RELATIONSHIPS,
        definition=SPARE_SFPS_DEFINITION,
    ),
    ExistingElementCase(
        name="attribute_renamed_to_the_name_of_another",
        operations=(RENAME_MANUFACTURER_TO_PART_NUMBER,),
        section=ATTRIBUTES,
        definition=PART_NUMBER_DEFINITION,
    ),
    ExistingElementCase(
        name="attribute_renamed_to_the_name_of_another_in_a_renamed_kind",
        operations=(
            RENAME_MANUFACTURER_TO_PART_NUMBER,
            rename_kind(kind=TestKind.DEVICE, name="Router", previous_name="Device"),
        ),
        section=ATTRIBUTES,
        definition=PART_NUMBER_DEFINITION,
    ),
    ExistingElementCase(
        name="attribute_renamed_to_the_name_of_another_in_a_kind_moved_to_another_namespace",
        operations=(
            RENAME_MANUFACTURER_TO_PART_NUMBER,
            rename_kind(kind=TestKind.DEVICE, name="Device", previous_name="Device", namespace="Lab"),
        ),
        section=ATTRIBUTES,
        definition=PART_NUMBER_DEFINITION,
    ),
    ExistingElementCase(
        name="relationship_renamed_to_the_name_of_an_inherited_one_in_a_renamed_kind",
        operations=(
            device_element_property(
                section=RELATIONSHIPS,
                name="spare_sfps",
                property_name="name",
                value="interfaces",
                previous="spare_sfps",
            ),
            rename_kind(kind=TestKind.DEVICE, name="Router", previous_name="Device"),
        ),
        section=RELATIONSHIPS,
        definition=INTERFACES_DEFINITION,
    ),
    ExistingElementCase(
        name="attribute_renamed_to_the_name_of_another_in_a_renamed_generic",
        operations=(
            SchemaOperation(
                operation_type=SchemaOperationType.ELEMENT_PROPERTY,
                kind=TestKind.INTERFACE,
                section=ATTRIBUTES,
                element_name="name",
                property_name="name",
                value="enabled",
                previous_value="name",
            ),
            rename_kind(kind=TestKind.INTERFACE, name="Port", previous_name="Interface"),
        ),
        section=ATTRIBUTES,
        definition=ENABLED_DEFINITION,
        kind=TestKind.INTERFACE,
    ),
]


@pytest.mark.parametrize("case", EXISTING_ELEMENT_CASES, ids=lambda case: case.name)
def test_element_that_the_kind_has_is_reported_with_the_definition_of_the_branch(
    equivalence_base_schema: SchemaBranch, case: ExistingElementCase
) -> None:
    result = check(schema=equivalence_base_schema, operations=[DESCRIBE_SFP, *case.operations])

    assert result.schema_error is None
    assert [(problem.position, problem.reason) for problem in result.problems] == [
        (1, SchemaChangeInvalidOperationReason.ELEMENT_EXISTS)
    ]
    node = equivalence_base_schema.get(name=case.kind, duplicate=False)
    elements = node.attributes if case.section == ATTRIBUTES else node.relationships
    (element_id,) = [element.id for element in elements if element.name == case.definition["name"]]
    assert result.problems[0].current_value == {"id": element_id, **case.definition}


def test_operation_that_an_earlier_operation_of_the_change_makes_valid_is_not_reported(
    equivalence_base_schema: SchemaBranch,
) -> None:
    result = check(
        schema=equivalence_base_schema,
        operations=[
            ADD_SERIAL,
            RELABEL_SERIAL,
            SchemaOperation(
                operation_type=SchemaOperationType.NODE_ADD,
                kind="TestingRack",
                node_type=SchemaOperationNodeType.NODE,
                value={"name": "Rack", "namespace": "Testing", "attributes": [{"name": "name", "kind": "Text"}]},
            ),
            SchemaOperation(
                operation_type=SchemaOperationType.ELEMENT_ADD,
                kind="TestingRack",
                section=ATTRIBUTES,
                element_name="height",
                value={"name": "height", "kind": "Number", "optional": True},
            ),
            rename_kind(kind=TestKind.TAG, name="Label", previous_name="Tag"),
            SchemaOperation(
                operation_type=SchemaOperationType.NODE_PROPERTY,
                kind="TestingLabel",
                property_name="label",
                value="Label",
                previous_value="Tag",
            ),
        ],
    )

    assert_no_problem(result)


def test_relationship_added_before_the_kind_it_points_to_is_not_reported(
    equivalence_base_schema: SchemaBranch,
) -> None:
    result = check(
        schema=equivalence_base_schema,
        operations=[
            SchemaOperation(
                operation_type=SchemaOperationType.ELEMENT_ADD,
                kind=TestKind.TAG,
                section=RELATIONSHIPS,
                element_name="rack",
                value={"name": "rack", "peer": "TestingRack", "cardinality": "one", "optional": True},
            ),
            SchemaOperation(
                operation_type=SchemaOperationType.NODE_ADD,
                kind="TestingRack",
                node_type=SchemaOperationNodeType.NODE,
                value={"name": "Rack", "namespace": "Testing", "attributes": [{"name": "name", "kind": "Text"}]},
            ),
        ],
    )

    assert_no_problem(result)


def test_operations_that_fit_a_schema_with_a_relationship_to_a_missing_kind_return_the_error_of_the_schema(
    equivalence_base_schema: SchemaBranch,
) -> None:
    result = check(
        schema=equivalence_base_schema,
        operations=[
            SchemaOperation(
                operation_type=SchemaOperationType.ELEMENT_ADD,
                kind=TestKind.TAG,
                section=RELATIONSHIPS,
                element_name="rack",
                value={"name": "rack", "peer": "TestingRack", "cardinality": "one", "optional": True},
            )
        ],
    )

    assert result == StagedOperationCheck(
        problems=(), schema_error="Unable to find the schema 'TestingRack' in the registry", schema=None
    )


def test_operations_that_fit_a_schema_with_an_order_on_a_missing_attribute_return_the_error_of_the_schema(
    equivalence_base_schema: SchemaBranch,
) -> None:
    result = check(
        schema=equivalence_base_schema,
        operations=[
            SchemaOperation(
                operation_type=SchemaOperationType.NODE_PROPERTY,
                kind=TestKind.TAG,
                property_name="order_by",
                value=["color__value"],
                previous_value=["name__value"],
            )
        ],
    )

    assert result == StagedOperationCheck(
        problems=(),
        schema_error="TestingTag.order_by: attribute 'color' not defined on this schema (entry: 'color__value').",
        schema=None,
    )


def test_operations_that_fit_a_schema_with_an_optional_number_pool_return_the_error_of_the_schema(
    equivalence_base_schema: SchemaBranch,
) -> None:
    result = check(
        schema=equivalence_base_schema,
        operations=[
            SchemaOperation(
                operation_type=SchemaOperationType.ELEMENT_ADD,
                kind=TestKind.TAG,
                section=ATTRIBUTES,
                element_name="sequence",
                value={"name": "sequence", "kind": "NumberPool", "optional": True},
            )
        ],
    )

    assert result == StagedOperationCheck(
        problems=(), schema_error="TestingTag.sequence is a NumberPool it can't be optional", schema=None
    )


def test_removal_of_a_generic_that_a_node_still_inherits_from_returns_the_error_of_the_schema(
    equivalence_base_schema: SchemaBranch,
) -> None:
    result = check(
        schema=equivalence_base_schema,
        operations=[SchemaOperation(operation_type=SchemaOperationType.NODE_REMOVE, kind=TestKind.INTERFACE_HOLDER)],
    )

    assert result == StagedOperationCheck(
        problems=(),
        schema_error=(
            f"'{TestKind.INTERFACE_HOLDER}' has been removed but is still referenced in "
            f"'{TestKind.DEVICE}.inherit_from'; keep it or remove the inherit_from reference"
        ),
        schema=None,
    )


@dataclass(frozen=True)
class RefusedCheckCase:
    name: str
    has_problem: bool
    has_schema_error: bool
    has_schema: bool


REFUSED_CHECK_CASES: list[RefusedCheckCase] = [
    RefusedCheckCase(name="no_outcome", has_problem=False, has_schema_error=False, has_schema=False),
    RefusedCheckCase(name="problem_and_schema_error", has_problem=True, has_schema_error=True, has_schema=False),
    RefusedCheckCase(name="problem_and_schema", has_problem=True, has_schema_error=False, has_schema=True),
    RefusedCheckCase(name="schema_error_and_schema", has_problem=False, has_schema_error=True, has_schema=True),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in REFUSED_CHECK_CASES])
def test_check_that_does_not_hold_exactly_one_outcome_is_refused(case: RefusedCheckCase) -> None:
    message = (
        "The check of a staged schema change holds exactly one of operations that no longer fit, a schema error and "
        "a schema"
    )

    with pytest.raises(ValueError, match=f"^{re.escape(message)}$"):
        StagedOperationCheck(
            problems=(removed(position=1),) if case.has_problem else (),
            schema_error="Unable to find the schema 'TestingRack'" if case.has_schema_error else None,
            schema=SchemaBranch(cache={}, name="device-serials") if case.has_schema else None,
        )


def test_check_leaves_the_schema_of_the_branch_unchanged(
    equivalence_base_schema: SchemaBranch, shared_schema_hashes_before_the_module: dict[str, str]
) -> None:
    result = check(schema=equivalence_base_schema, operations=[ADD_SERIAL, RELABEL_TAG])

    assert_no_problem(result)
    assert schema_content_hashes(equivalence_base_schema) == shared_schema_hashes_before_the_module


def test_check_that_finds_no_problem_returns_the_processed_schema_with_the_operations_applied(
    equivalence_base_schema: SchemaBranch,
) -> None:
    result = check(schema=equivalence_base_schema, operations=[ADD_SERIAL, RELABEL_TAG])

    assert (result.problems, result.schema_error) == ((), None)
    assert result.schema is not None
    assert result.schema is not equivalence_base_schema
    assert result.schema.get(name=TestKind.DEVICE, duplicate=False).get_attribute(name="serial").label == "Serial"
    assert result.schema.get(name=TestKind.TAG, duplicate=False).label == "Label"
    assert sorted(result.schema.all_names) == sorted(equivalence_base_schema.all_names)
