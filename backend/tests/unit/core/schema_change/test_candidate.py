import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import pytest

from infrahub.api.schema import SchemaLoadAPI
from infrahub.core.constants import (
    BranchSupportType,
    HashableModelState,
    SchemaOperationCause,
    SchemaPathType,
    UpdateValidationErrorType,
)
from infrahub.core.models import SchemaItemCause
from infrahub.core.path import SchemaPath
from infrahub.core.schema import (
    AttributeSchema,
    DropdownChoice,
    GenericSchema,
    NodeSchema,
    SchemaRoot,
    SchemaWarning,
    SchemaWarningKind,
    SchemaWarningType,
    internal_schema,
)
from infrahub.core.schema.attribute_parameters import TextAttributeParameters
from infrahub.core.schema.cleared_fields import SchemaFieldClearer, SchemaFieldClears, SchemaFieldClearsReader
from infrahub.core.schema.derivation import SchemaDerivation, SchemaValueRef
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.schema_change.applier import SchemaChangeApplier
from infrahub.core.schema_change.candidate import SchemaCandidate, SchemaCandidateBuilder
from infrahub.core.schema_change.candidate_comparer import SchemaCandidateComparer
from infrahub.core.schema_change.cause_linker import SchemaCauseLinker
from infrahub.core.schema_change.enums import SchemaOperationSection, SchemaOperationType
from infrahub.core.schema_change.factory import build_schema_candidate_builder
from infrahub.core.schema_change.operation_builder import SchemaOperationBuilder
from infrahub.core.schema_change.operations import SchemaOperation
from infrahub.core.schema_change.schema_processor import SchemaBranchProcessor
from infrahub.core.schema_change.submitted_candidate import build_candidate_from_schemas
from infrahub.exceptions import (
    SchemaDerivationError,
    SchemaInheritedNameTakenError,
    SchemaNameReusedError,
    SchemaNotFoundError,
    SchemaOperationsRebuildError,
    SchemaOperationTargetExistsError,
    SchemaOperationTargetNotFoundError,
)
from tests.constants import TestKind
from tests.helpers.schema.item import build_item_schema_root
from tests.unit.core.schema_change.helpers import (
    BASE_NAMESPACE,
    BOUNDS_POOL_ATTRIBUTE,
    COUNTER_KIND,
    MANUFACTURER_PARAMETERS,
    RANGES_POOL_ATTRIBUTE,
    TAG_STATUS_ATTRIBUTE,
    VIRTUAL_INTERFACE_MEMBERS_RELATIONSHIP,
    ApplierCall,
    BrokenRecordOperationBuilder,
    BrokenRecordProcessor,
    FixedDerivationsProcessor,
    FixedOperationsBuilder,
    RecordingSchemaChangeApplier,
    SchemaLoadResult,
    assert_same_load_result,
    base_generic_definition,
    base_node_definition,
    build_base_schema_root,
    build_core_generics_schema_root,
    build_direct_load_result,
    build_processed_schema,
    node_file_payload,
    schema_file_with_nulls,
    stated_base_node,
    summarize_load_result,
    with_physical_interface_attributes,
)

UNKNOWN_KIND_ID = "0e7b5c2a-91d4-4f6e-b3a8-5d2c7f10e946"
INTERFACE_ENABLED_ATTRIBUTE = "enabled"
PHYSICAL_INTERFACE_TYPE_ATTRIBUTE = "phys_type"
TAG_STATUS_CHOICES_BEFORE: list[dict[str, str]] = [
    {"name": "active", "color": "#2e7d32"},
    {"name": "reserved", "color": "#f9a825"},
    {"name": "retired", "color": "#c62828"},
]
DEVICE_AIRFLOW_ENUM_BEFORE = [
    "Front to rear",
    "Rear to front",
    "Left to right",
    "Right to left",
    "Side to rear",
    "Rear to side",
    "Bottom to top",
    "Top to bottom",
    "Passive",
    "Mixed",
]


def _candidate_builder(
    *, operation_builder: SchemaOperationBuilder, applier: SchemaChangeApplier
) -> SchemaCandidateBuilder:
    return SchemaCandidateBuilder(
        clearer=SchemaFieldClearer(),
        operation_builder=operation_builder,
        applier=applier,
        comparer=SchemaCandidateComparer(),
        linker=SchemaCauseLinker(),
    )


@dataclass(frozen=True)
class CandidateCase:
    name: str
    schema_file: Callable[[], SchemaRoot]
    operations: list[SchemaOperation]
    """The operations of the same change, written by hand."""

    expected_changed_kinds: list[str]
    expected_migrations: list[tuple[str, str]]
    expected_constraints: list[tuple[str, str]]


def _add_dropdown_choice() -> SchemaRoot:
    tag = base_node_definition(TestKind.TAG)
    status = tag.get_attribute(name=TAG_STATUS_ATTRIBUTE)
    status.choices = [*(status.choices or []), DropdownChoice(name="planned", color="#1565c0")]
    return SchemaRoot(nodes=[tag])


def _add_enum_value() -> SchemaRoot:
    device = base_node_definition(TestKind.DEVICE)
    device.get_attribute(name="airflow").enum = [*DEVICE_AIRFLOW_ENUM_BEFORE, "Unknown"]
    return SchemaRoot(nodes=[device])


RELABEL_ATTRIBUTE_OPERATIONS = [
    SchemaOperation(
        operation_type=SchemaOperationType.ELEMENT_PROPERTY,
        kind=TestKind.DEVICE,
        section=SchemaOperationSection.ATTRIBUTES,
        element_name="manufacturer",
        property_name="label",
        value="Maker",
        previous_value="Manufacturer",
    )
]


def _relabel_attribute() -> SchemaRoot:
    device = base_node_definition(TestKind.DEVICE)
    device.get_attribute(name="manufacturer").label = "Maker"
    return SchemaRoot(nodes=[device])


def _remove_attribute() -> SchemaRoot:
    device = base_node_definition(TestKind.DEVICE)
    device.get_attribute(name="weight").state = HashableModelState.ABSENT
    return SchemaRoot(nodes=[device])


CANDIDATE_CASES = [
    CandidateCase(
        name="dropdown_choice_added",
        schema_file=_add_dropdown_choice,
        operations=[
            SchemaOperation(
                operation_type=SchemaOperationType.ELEMENT_PROPERTY,
                kind=TestKind.TAG,
                section=SchemaOperationSection.ATTRIBUTES,
                element_name=TAG_STATUS_ATTRIBUTE,
                property_name="choices",
                value=[*TAG_STATUS_CHOICES_BEFORE, {"name": "planned", "color": "#1565c0"}],
                previous_value=TAG_STATUS_CHOICES_BEFORE,
            )
        ],
        expected_changed_kinds=[TestKind.TAG],
        expected_migrations=[],
        expected_constraints=[("attribute.choices.update", "schema/TestingTag/status/choices")],
    ),
    CandidateCase(
        name="enum_value_added",
        schema_file=_add_enum_value,
        operations=[
            SchemaOperation(
                operation_type=SchemaOperationType.ELEMENT_PROPERTY,
                kind=TestKind.DEVICE,
                section=SchemaOperationSection.ATTRIBUTES,
                element_name="airflow",
                property_name="enum",
                value=[*DEVICE_AIRFLOW_ENUM_BEFORE, "Unknown"],
                previous_value=DEVICE_AIRFLOW_ENUM_BEFORE,
            )
        ],
        expected_changed_kinds=[TestKind.DEVICE],
        expected_migrations=[],
        expected_constraints=[("attribute.enum.update", "schema/TestingDevice/airflow/enum")],
    ),
    CandidateCase(
        name="attribute_label_changed",
        schema_file=_relabel_attribute,
        operations=RELABEL_ATTRIBUTE_OPERATIONS,
        expected_changed_kinds=[TestKind.DEVICE],
        expected_migrations=[],
        expected_constraints=[],
    ),
    CandidateCase(
        name="attribute_removed",
        schema_file=_remove_attribute,
        operations=[
            SchemaOperation(
                operation_type=SchemaOperationType.ELEMENT_REMOVE,
                kind=TestKind.DEVICE,
                section=SchemaOperationSection.ATTRIBUTES,
                element_name="weight",
            )
        ],
        expected_changed_kinds=[TestKind.DEVICE],
        expected_migrations=[("node.attribute.remove", "schema/TestingDevice/weight")],
        expected_constraints=[("node.attribute.remove", "schema/TestingDevice/weight")],
    ),
]


@pytest.mark.parametrize("test_case", CANDIDATE_CASES, ids=lambda case: case.name)
def test_a_schema_file_and_its_operations_give_the_same_candidate(
    equivalence_base_schema: SchemaBranch, test_case: CandidateCase
) -> None:
    builder = build_schema_candidate_builder()

    from_file = builder.from_schema_root(
        branch_schema=equivalence_base_schema,
        schema_root=test_case.schema_file(),
        default_branch_schema=equivalence_base_schema,
        clears=SchemaFieldClears(),
    )
    from_operations = builder.from_operations(
        branch_schema=equivalence_base_schema,
        operations=test_case.operations,
        default_branch_schema=equivalence_base_schema,
    )

    file_summary = summarize_load_result(SchemaLoadResult(schema=from_file.schema, validation=from_file.validation))
    operations_summary = summarize_load_result(
        SchemaLoadResult(schema=from_operations.schema, validation=from_operations.validation)
    )
    assert from_operations.validation.diff.model_dump() == from_file.validation.diff.model_dump()
    assert sorted(from_file.validation.diff.changed) == test_case.expected_changed_kinds
    assert (file_summary.migrations, file_summary.constraints) == (
        test_case.expected_migrations,
        test_case.expected_constraints,
    )
    assert (operations_summary.migrations, operations_summary.constraints) == (
        test_case.expected_migrations,
        test_case.expected_constraints,
    )
    assert operations_summary.kind_hashes == file_summary.kind_hashes
    assert (from_file.validation.errors, from_operations.validation.errors) == ([], [])


def test_a_file_that_changes_nothing_gives_an_empty_diff_and_applies_no_operation(
    equivalence_base_schema: SchemaBranch,
) -> None:
    applier = RecordingSchemaChangeApplier(processor=SchemaBranchProcessor())
    builder = _candidate_builder(operation_builder=SchemaOperationBuilder(), applier=applier)

    candidate = builder.from_schema_root(
        branch_schema=equivalence_base_schema,
        schema_root=build_base_schema_root(),
        default_branch_schema=equivalence_base_schema,
        clears=SchemaFieldClears(),
    )

    assert applier.calls == []
    assert candidate.operations == []
    assert candidate.validation.diff.all == []
    assert (candidate.validation.migrations, candidate.validation.constraints) == ([], [])
    assert candidate.warnings == []


def test_a_schema_file_gives_the_schema_that_its_operations_build(equivalence_base_schema: SchemaBranch) -> None:
    applier = RecordingSchemaChangeApplier(processor=SchemaBranchProcessor())
    builder = _candidate_builder(operation_builder=SchemaOperationBuilder(), applier=applier)

    candidate = builder.from_schema_root(
        branch_schema=equivalence_base_schema,
        schema_root=_relabel_attribute(),
        default_branch_schema=equivalence_base_schema,
        clears=SchemaFieldClears(),
    )

    assert applier.calls == [
        ApplierCall(
            target_schema=equivalence_base_schema,
            operations=RELABEL_ATTRIBUTE_OPERATIONS,
            default_branch_schema=equivalence_base_schema,
        )
    ]
    assert candidate.operations == RELABEL_ATTRIBUTE_OPERATIONS
    direct_load = build_direct_load_result(
        branch_schema=equivalence_base_schema,
        schema_root=_relabel_attribute(),
        default_branch_schema=equivalence_base_schema,
    )
    assert_same_load_result(
        expected=direct_load, actual=SchemaLoadResult(schema=candidate.schema, validation=candidate.validation)
    )
    assert candidate.validation.diff.model_dump() == direct_load.validation.diff.model_dump()


@dataclass(frozen=True)
class RebuildFailureCase:
    name: str
    schema_file: Callable[[], SchemaRoot]
    operations: list[SchemaOperation]
    """The operations that the operation builder returns in place of those of the schema file."""

    expected_kinds: str
    expected_cause: type[Exception] | None


REBUILD_FAILURE_CASES = [
    RebuildFailureCase(
        name="operations_miss_a_change_of_the_file",
        schema_file=_relabel_attribute,
        operations=[],
        expected_kinds="ProfileTestingDevice, TemplateTestingDevice, TestingDevice",
        expected_cause=None,
    ),
    RebuildFailureCase(
        name="operation_names_a_missing_attribute",
        schema_file=build_base_schema_root,
        operations=[
            SchemaOperation(
                operation_type=SchemaOperationType.ELEMENT_REMOVE,
                kind=TestKind.TAG,
                section=SchemaOperationSection.ATTRIBUTES,
                element_name="missing",
            )
        ],
        expected_kinds="TestingTag",
        expected_cause=SchemaOperationTargetNotFoundError,
    ),
    RebuildFailureCase(
        name="operation_adds_an_existing_attribute",
        schema_file=build_base_schema_root,
        operations=[
            SchemaOperation(
                operation_type=SchemaOperationType.ELEMENT_ADD,
                kind=TestKind.DEVICE,
                section=SchemaOperationSection.ATTRIBUTES,
                element_name="weight",
                value={"name": "weight", "kind": "Number", "optional": True},
            )
        ],
        expected_kinds="TestingDevice",
        expected_cause=SchemaOperationTargetExistsError,
    ),
    RebuildFailureCase(
        name="operation_names_a_property_that_the_applier_cannot_set",
        schema_file=build_base_schema_root,
        operations=[
            SchemaOperation(
                operation_type=SchemaOperationType.ELEMENT_PROPERTY,
                kind=TestKind.TAG,
                section=SchemaOperationSection.ATTRIBUTES,
                element_name="name",
                property_name="not_a_property",
                value="value",
                previous_value=None,
            )
        ],
        expected_kinds="TestingTag",
        expected_cause=ValueError,
    ),
]


@pytest.mark.parametrize("test_case", REBUILD_FAILURE_CASES, ids=lambda case: case.name)
def test_a_schema_file_whose_operations_do_not_rebuild_its_schema_is_refused(
    equivalence_base_schema: SchemaBranch, test_case: RebuildFailureCase
) -> None:
    builder = _candidate_builder(
        operation_builder=FixedOperationsBuilder(operations=test_case.operations),
        applier=SchemaChangeApplier(processor=SchemaBranchProcessor()),
    )

    with pytest.raises(
        SchemaOperationsRebuildError,
        match=(
            r"^The schema change cannot be built accurately, so the request was not completed\. This is an error in "
            r"Infrahub, not in the schema file: the operations built from the file do not rebuild its schema for the "
            rf"kinds {test_case.expected_kinds}\.$"
        ),
    ) as exc_info:
        builder.from_schema_root(
            branch_schema=equivalence_base_schema,
            schema_root=test_case.schema_file(),
            default_branch_schema=equivalence_base_schema,
            clears=SchemaFieldClears(),
        )

    cause = exc_info.value.__cause__
    assert (None if cause is None else type(cause)) is test_case.expected_cause


@dataclass(frozen=True)
class BrokenRecordCase:
    name: str
    operation_builder: SchemaOperationBuilder
    applier: SchemaChangeApplier


BROKEN_RECORD_CASES: list[BrokenRecordCase] = [
    BrokenRecordCase(
        name="record_broken_while_the_schema_file_is_processed",
        operation_builder=BrokenRecordOperationBuilder(),
        applier=SchemaChangeApplier(processor=SchemaBranchProcessor()),
    ),
    BrokenRecordCase(
        name="record_broken_while_the_operations_are_applied",
        operation_builder=SchemaOperationBuilder(),
        applier=SchemaChangeApplier(processor=BrokenRecordProcessor()),
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in BROKEN_RECORD_CASES])
def test_a_record_that_breaks_its_rules_is_raised_as_itself_and_not_as_a_fault_of_the_schema_file(
    equivalence_base_schema: SchemaBranch, test_case: BrokenRecordCase
) -> None:
    builder = _candidate_builder(operation_builder=test_case.operation_builder, applier=test_case.applier)

    with pytest.raises(
        SchemaDerivationError,
        match=(
            r"^A derivation names at least one source\. This is an error in Infrahub, not in the schema\. "
            r"Report it together with the schema that was being processed\.$"
        ),
    ):
        build_candidate_from_schemas(
            candidate_builder=builder,
            branch_schema=equivalence_base_schema,
            default_branch_schema=equivalence_base_schema,
            schemas=[_relabel_attribute()],
            clears=SchemaFieldClears(),
        )


def _chain_attribute_renames(schema: SchemaBranch) -> SchemaRoot:
    tag = stated_base_node(schema, TestKind.TAG)
    tag.get_attribute(name=TAG_STATUS_ATTRIBUTE).name = "state"
    tag.get_attribute(name="description").name = TAG_STATUS_ATTRIBUTE
    return SchemaRoot(nodes=[tag])


def _swap_attribute_names(schema: SchemaBranch) -> SchemaRoot:
    tag = stated_base_node(schema, TestKind.TAG)
    status = tag.get_attribute(name=TAG_STATUS_ATTRIBUTE)
    description = tag.get_attribute(name="description")
    status.name, description.name = "description", TAG_STATUS_ATTRIBUTE
    return SchemaRoot(nodes=[tag])


def _rename_attribute_and_add_one_under_its_name(schema: SchemaBranch) -> SchemaRoot:
    tag = stated_base_node(schema, TestKind.TAG)
    tag.get_attribute(name="description").name = "notes"
    tag.attributes.append(AttributeSchema(name="description", kind="TextArea", optional=True))
    return SchemaRoot(nodes=[tag])


def _remove_attribute_and_rename_another_onto_it(schema: SchemaBranch) -> SchemaRoot:
    tag = stated_base_node(schema, TestKind.TAG)
    tag.get_attribute(name=TAG_STATUS_ATTRIBUTE).state = HashableModelState.ABSENT
    tag.get_attribute(name="description").name = TAG_STATUS_ATTRIBUTE
    return SchemaRoot(nodes=[tag])


def _swap_kind_names(schema: SchemaBranch) -> SchemaRoot:
    tag = stated_base_node(schema, TestKind.TAG)
    sfp = stated_base_node(schema, TestKind.SFP)
    tag.name, sfp.name = "Sfp", "Tag"
    return SchemaRoot(nodes=[tag, sfp])


def _new_tag_kind() -> NodeSchema:
    return NodeSchema(
        name="Tag",
        namespace=BASE_NAMESPACE,
        label="Tag",
        attributes=[AttributeSchema(name="code", kind="Text", unique=True)],
    )


def _rename_kind_and_add_a_kind_under_its_name_after_it(schema: SchemaBranch) -> SchemaRoot:
    tag = stated_base_node(schema, TestKind.TAG)
    tag.name = "Label"
    return SchemaRoot(nodes=[tag, _new_tag_kind()])


def _rename_kind_and_add_a_kind_under_its_name_before_it(schema: SchemaBranch) -> SchemaRoot:
    tag = stated_base_node(schema, TestKind.TAG)
    tag.name = "Label"
    return SchemaRoot(nodes=[_new_tag_kind(), tag])


def _stated_generic(schema: SchemaBranch, kind: str) -> GenericSchema:
    """Return a base generic as a schema file states it, with the IDs that the branch schema holds for it and its fields."""
    stored = schema.get(name=kind, duplicate=False)
    generic = base_generic_definition(kind)
    generic.id = stored.id
    for attribute in generic.attributes:
        attribute.id = stored.get_attribute(name=attribute.name).id
    for relationship in generic.relationships:
        relationship.id = stored.get_relationship(name=relationship.name).id
    return generic


def _rename_generic_attribute_and_inheriting_node_attribute_onto_it(schema: SchemaBranch) -> SchemaRoot:
    interface = _stated_generic(schema, TestKind.INTERFACE)
    interface.get_attribute(name=INTERFACE_ENABLED_ATTRIBUTE).name = "admin_enabled"
    physical_interface = stated_base_node(schema, TestKind.PHYSICAL_INTERFACE)
    physical_interface.get_attribute(name=PHYSICAL_INTERFACE_TYPE_ATTRIBUTE).name = INTERFACE_ENABLED_ATTRIBUTE
    return SchemaRoot(generics=[interface], nodes=[physical_interface])


def _rename_inheriting_node_attribute_and_generic_attribute_onto_it(schema: SchemaBranch) -> SchemaRoot:
    physical_interface = stated_base_node(schema, TestKind.PHYSICAL_INTERFACE)
    physical_interface.get_attribute(name=PHYSICAL_INTERFACE_TYPE_ATTRIBUTE).name = "port_type"
    interface = _stated_generic(schema, TestKind.INTERFACE)
    interface.get_attribute(name=INTERFACE_ENABLED_ATTRIBUTE).name = PHYSICAL_INTERFACE_TYPE_ATTRIBUTE
    return SchemaRoot(generics=[interface], nodes=[physical_interface])


def _remove_inheriting_node_attribute_and_rename_generic_attribute_onto_it(schema: SchemaBranch) -> SchemaRoot:
    physical_interface = stated_base_node(schema, TestKind.PHYSICAL_INTERFACE)
    physical_interface.get_attribute(name=PHYSICAL_INTERFACE_TYPE_ATTRIBUTE).state = HashableModelState.ABSENT
    interface = _stated_generic(schema, TestKind.INTERFACE)
    interface.get_attribute(name=INTERFACE_ENABLED_ATTRIBUTE).name = PHYSICAL_INTERFACE_TYPE_ATTRIBUTE
    return SchemaRoot(generics=[interface], nodes=[physical_interface])


@dataclass(frozen=True)
class ReusedNameCase:
    name: str
    schema_file: Callable[[SchemaBranch], SchemaRoot]
    expected_message: str


def _reused_field_name_message(field_type: str, name: str, kind: str) -> str:
    return (
        f"The schema load frees the {field_type} name '{name}' of the kind {kind} and gives it to another "
        f"{field_type}, which Infrahub cannot apply in one load. Load the changes in separate steps, so that no load "
        "both frees and reuses a name."
    )


def _reused_kind_message(kind: str) -> str:
    return (
        f"The schema load frees the kind {kind} and gives it to another kind, which Infrahub cannot apply in one "
        "load. Load the changes in separate steps, so that no load both frees and reuses a kind."
    )


REUSED_NAME_CASES = [
    ReusedNameCase(
        name="chained_attribute_renames",
        schema_file=_chain_attribute_renames,
        expected_message=_reused_field_name_message("attribute", TAG_STATUS_ATTRIBUTE, TestKind.TAG),
    ),
    ReusedNameCase(
        name="swapped_attribute_names",
        schema_file=_swap_attribute_names,
        expected_message=_reused_field_name_message("attribute", "description", TestKind.TAG),
    ),
    ReusedNameCase(
        name="attribute_renamed_and_another_added_under_its_name",
        schema_file=_rename_attribute_and_add_one_under_its_name,
        expected_message=_reused_field_name_message("attribute", "description", TestKind.TAG),
    ),
    ReusedNameCase(
        name="attribute_removed_and_another_renamed_onto_its_name",
        schema_file=_remove_attribute_and_rename_another_onto_it,
        expected_message=_reused_field_name_message("attribute", TAG_STATUS_ATTRIBUTE, TestKind.TAG),
    ),
    ReusedNameCase(
        name="swapped_kind_names",
        schema_file=_swap_kind_names,
        expected_message=_reused_kind_message(TestKind.SFP),
    ),
    ReusedNameCase(
        name="kind_renamed_and_a_new_kind_added_under_its_name_after_it",
        schema_file=_rename_kind_and_add_a_kind_under_its_name_after_it,
        expected_message=_reused_kind_message(TestKind.TAG),
    ),
    ReusedNameCase(
        name="kind_renamed_and_a_new_kind_added_under_its_name_before_it",
        schema_file=_rename_kind_and_add_a_kind_under_its_name_before_it,
        expected_message=_reused_kind_message(TestKind.TAG),
    ),
    ReusedNameCase(
        name="generic_attribute_renamed_and_an_inheriting_node_attribute_renamed_onto_its_name",
        schema_file=_rename_generic_attribute_and_inheriting_node_attribute_onto_it,
        expected_message=_reused_field_name_message(
            "attribute", INTERFACE_ENABLED_ATTRIBUTE, TestKind.PHYSICAL_INTERFACE
        ),
    ),
    ReusedNameCase(
        name="inheriting_node_attribute_renamed_and_a_generic_attribute_renamed_onto_its_name",
        schema_file=_rename_inheriting_node_attribute_and_generic_attribute_onto_it,
        expected_message=_reused_field_name_message(
            "attribute", PHYSICAL_INTERFACE_TYPE_ATTRIBUTE, TestKind.PHYSICAL_INTERFACE
        ),
    ),
    ReusedNameCase(
        name="inheriting_node_attribute_removed_and_a_generic_attribute_renamed_onto_its_name",
        schema_file=_remove_inheriting_node_attribute_and_rename_generic_attribute_onto_it,
        expected_message=_reused_field_name_message(
            "attribute", PHYSICAL_INTERFACE_TYPE_ATTRIBUTE, TestKind.PHYSICAL_INTERFACE
        ),
    ),
]


@pytest.mark.parametrize("test_case", REUSED_NAME_CASES, ids=lambda case: case.name)
def test_a_schema_file_that_frees_and_reuses_a_name_is_refused_before_any_operation_is_applied(
    equivalence_base_schema: SchemaBranch, test_case: ReusedNameCase
) -> None:
    applier = RecordingSchemaChangeApplier(processor=SchemaBranchProcessor())
    builder = _candidate_builder(operation_builder=SchemaOperationBuilder(), applier=applier)

    with pytest.raises(SchemaNameReusedError, match=rf"^{re.escape(test_case.expected_message)}$"):
        builder.from_schema_root(
            branch_schema=equivalence_base_schema,
            schema_root=test_case.schema_file(equivalence_base_schema),
            default_branch_schema=equivalence_base_schema,
            clears=SchemaFieldClears(),
        )

    assert applier.calls == []


PHYSICAL_INTERFACE_ADMIN_ENABLED_ATTRIBUTE = "admin_enabled"
PHYSICAL_INTERFACE_PORT_SPEED_ATTRIBUTE = "port_speed"


@pytest.fixture(scope="module")
def admin_enabled_base_schema(equivalence_base_schema: SchemaBranch) -> SchemaBranch:
    """The base schema in which the physical interface defines `admin_enabled` and inherits `enabled`."""
    return with_physical_interface_attributes(equivalence_base_schema, [PHYSICAL_INTERFACE_ADMIN_ENABLED_ATTRIBUTE])


def _stated_physical_interface(schema: SchemaBranch) -> NodeSchema:
    """Return the physical interface as a schema file states it, with the attributes of its own that `schema` adds."""
    stored = schema.get(name=TestKind.PHYSICAL_INTERFACE, duplicate=False)
    physical_interface = stated_base_node(schema, TestKind.PHYSICAL_INTERFACE)
    stated_names = set(physical_interface.attribute_names)
    physical_interface.attributes.extend(
        AttributeSchema(name=attribute.name, kind=attribute.kind, optional=True, id=attribute.id)
        for attribute in stored.attributes
        if not attribute.inherited and attribute.name not in stated_names
    )
    return physical_interface


def _rename_generic_attribute(schema: SchemaBranch, new_name: str) -> GenericSchema:
    interface = _stated_generic(schema, TestKind.INTERFACE)
    interface.get_attribute(name=INTERFACE_ENABLED_ATTRIBUTE).name = new_name
    return interface


def _rename_generic_attribute_onto_an_inheriting_node_attribute(schema: SchemaBranch) -> SchemaRoot:
    return SchemaRoot(generics=[_rename_generic_attribute(schema, PHYSICAL_INTERFACE_ADMIN_ENABLED_ATTRIBUTE)])


def _rename_generic_attribute_onto_an_attribute_the_inheriting_node_adds(schema: SchemaBranch) -> SchemaRoot:
    physical_interface = _stated_physical_interface(schema)
    physical_interface.attributes.append(
        AttributeSchema(name=PHYSICAL_INTERFACE_PORT_SPEED_ATTRIBUTE, kind="Boolean", optional=True)
    )
    return SchemaRoot(
        generics=[_rename_generic_attribute(schema, PHYSICAL_INTERFACE_PORT_SPEED_ATTRIBUTE)],
        nodes=[physical_interface],
    )


def _rename_generic_attribute_onto_a_name_the_inheriting_node_renames_its_attribute_to(
    schema: SchemaBranch,
) -> SchemaRoot:
    physical_interface = _stated_physical_interface(schema)
    physical_interface.get_attribute(
        name=PHYSICAL_INTERFACE_ADMIN_ENABLED_ATTRIBUTE
    ).name = PHYSICAL_INTERFACE_PORT_SPEED_ATTRIBUTE
    return SchemaRoot(
        generics=[_rename_generic_attribute(schema, PHYSICAL_INTERFACE_PORT_SPEED_ATTRIBUTE)],
        nodes=[physical_interface],
    )


@dataclass(frozen=True)
class InheritedNameTakenCase:
    name: str
    schema_file: Callable[[SchemaBranch], SchemaRoot]
    taken_name: str
    in_same_load: bool


INHERITED_NAME_TAKEN_CASES = [
    InheritedNameTakenCase(
        name="inheriting_kind_already_owns_the_name",
        schema_file=_rename_generic_attribute_onto_an_inheriting_node_attribute,
        taken_name=PHYSICAL_INTERFACE_ADMIN_ENABLED_ATTRIBUTE,
        in_same_load=False,
    ),
    InheritedNameTakenCase(
        name="inheriting_kind_adds_the_name_in_the_same_load",
        schema_file=_rename_generic_attribute_onto_an_attribute_the_inheriting_node_adds,
        taken_name=PHYSICAL_INTERFACE_PORT_SPEED_ATTRIBUTE,
        in_same_load=True,
    ),
    InheritedNameTakenCase(
        name="inheriting_kind_renames_its_own_attribute_to_the_name_in_the_same_load",
        schema_file=_rename_generic_attribute_onto_a_name_the_inheriting_node_renames_its_attribute_to,
        taken_name=PHYSICAL_INTERFACE_PORT_SPEED_ATTRIBUTE,
        in_same_load=True,
    ),
]


@pytest.mark.parametrize("test_case", INHERITED_NAME_TAKEN_CASES, ids=lambda case: case.name)
def test_a_generic_attribute_renamed_onto_an_inheriting_kinds_own_attribute_name_is_refused(
    admin_enabled_base_schema: SchemaBranch, test_case: InheritedNameTakenCase
) -> None:
    builder, applier = _builder_with_recording_applier()
    if test_case.in_same_load:
        expected_message = (
            f"The schema load renames an attribute of the generic {TestKind.INTERFACE} to '{test_case.taken_name}', "
            f"which the kind {TestKind.PHYSICAL_INTERFACE} also gets as its own attribute in the same load. Use a "
            "different name for one of the two attributes."
        )
    else:
        expected_message = (
            f"The schema load renames an attribute of the generic {TestKind.INTERFACE} to '{test_case.taken_name}', "
            f"which the kind {TestKind.PHYSICAL_INTERFACE} uses for its own attribute. Rename or remove the "
            f"attribute '{test_case.taken_name}' of {TestKind.PHYSICAL_INTERFACE} in a separate load first."
        )

    with pytest.raises(SchemaInheritedNameTakenError, match=rf"^{re.escape(expected_message)}$"):
        builder.from_schema_root(
            branch_schema=admin_enabled_base_schema,
            schema_root=test_case.schema_file(admin_enabled_base_schema),
            default_branch_schema=admin_enabled_base_schema,
            clears=SchemaFieldClears(),
        )

    assert applier.calls == []


def _migrations(candidate: SchemaCandidate) -> list[tuple[str, str]]:
    return sorted(
        (migration.migration_name, migration.path.get_path()) for migration in candidate.validation.migrations
    )


def test_a_generic_attribute_rename_onto_a_name_of_a_kind_that_the_load_removes_is_accepted() -> None:
    """The interface kinds do not fit, because another kind has a relationship to the kind that would be removed."""
    item_base_schema = build_processed_schema(
        [
            SchemaRoot(**internal_schema),
            build_core_generics_schema_root(),
            build_item_schema_root(note_revision_name="version"),
        ]
    )
    schema_file = build_item_schema_root(revision_name="version", note_revision_name="version")
    next(node for node in schema_file.nodes if node.kind == "TestingNote").state = HashableModelState.ABSENT

    candidate = build_schema_candidate_builder().from_schema_root(
        branch_schema=item_base_schema,
        schema_root=schema_file,
        default_branch_schema=item_base_schema,
        clears=SchemaFieldClears(),
    )

    assert candidate.validation.errors == []
    assert _migrations(candidate) == [
        ("attribute.name.update", "schema/TestingItem/version/name"),
        ("node.remove", "schema/TestingNote"),
    ]


def test_a_generic_attribute_rename_onto_a_name_of_a_kind_that_overrides_the_old_attribute_is_accepted(
    equivalence_base_schema: SchemaBranch,
) -> None:
    branch_schema = with_physical_interface_attributes(
        equivalence_base_schema, [INTERFACE_ENABLED_ATTRIBUTE, PHYSICAL_INTERFACE_ADMIN_ENABLED_ATTRIBUTE]
    )

    candidate = build_schema_candidate_builder().from_schema_root(
        branch_schema=branch_schema,
        schema_root=_rename_generic_attribute_onto_an_inheriting_node_attribute(branch_schema),
        default_branch_schema=branch_schema,
        clears=SchemaFieldClears(),
    )

    assert candidate.validation.errors == []
    assert _migrations(candidate) == [("attribute.name.update", "schema/TestingInterface/admin_enabled/name")]


def test_a_schema_file_that_gives_an_existing_kind_an_unknown_id_is_refused_before_any_operation_is_applied(
    equivalence_base_schema: SchemaBranch,
) -> None:
    applier = RecordingSchemaChangeApplier(processor=SchemaBranchProcessor())
    builder = _candidate_builder(operation_builder=SchemaOperationBuilder(), applier=applier)
    tag = base_node_definition(TestKind.TAG)
    tag.id = UNKNOWN_KIND_ID

    with pytest.raises(SchemaNotFoundError) as exc_info:
        builder.from_schema_root(
            branch_schema=equivalence_base_schema,
            schema_root=SchemaRoot(nodes=[tag]),
            default_branch_schema=equivalence_base_schema,
            clears=SchemaFieldClears(),
        )

    assert (exc_info.value.message, exc_info.value.identifier, exc_info.value.branch_name) == (
        f"Unable to find the Schema associated with {UNKNOWN_KIND_ID}, {TestKind.TAG}",
        UNKNOWN_KIND_ID,
        equivalence_base_schema.name,
    )
    assert applier.calls == []


def test_operations_are_applied_once(equivalence_base_schema: SchemaBranch) -> None:
    applier = RecordingSchemaChangeApplier(processor=SchemaBranchProcessor())
    builder = _candidate_builder(operation_builder=SchemaOperationBuilder(), applier=applier)

    candidate = builder.from_operations(
        branch_schema=equivalence_base_schema,
        operations=RELABEL_ATTRIBUTE_OPERATIONS,
        default_branch_schema=equivalence_base_schema,
    )

    assert applier.calls == [
        ApplierCall(
            target_schema=equivalence_base_schema,
            operations=RELABEL_ATTRIBUTE_OPERATIONS,
            default_branch_schema=equivalence_base_schema,
        )
    ]
    assert sorted(candidate.validation.diff.changed) == [TestKind.DEVICE]


def _remove_weight_and_relabel_manufacturer() -> SchemaRoot:
    device = base_node_definition(TestKind.DEVICE)
    device.get_attribute(name="weight").state = HashableModelState.ABSENT
    device.get_attribute(name="manufacturer").label = "Maker"
    return SchemaRoot(nodes=[device])


REMOVE_WEIGHT_AND_RELABEL_MANUFACTURER_OPERATIONS = [
    SchemaOperation(
        operation_type=SchemaOperationType.ELEMENT_REMOVE,
        kind=TestKind.DEVICE,
        section=SchemaOperationSection.ATTRIBUTES,
        element_name="weight",
    ),
    *RELABEL_ATTRIBUTE_OPERATIONS,
]
WEIGHT_FROM_MANUFACTURER_LABEL = SchemaDerivation(
    derived=SchemaValueRef(kind=TestKind.DEVICE, path_type=SchemaPathType.ATTRIBUTE, element_name="weight"),
    sources=(
        SchemaValueRef(
            kind=TestKind.DEVICE,
            path_type=SchemaPathType.ATTRIBUTE,
            element_name="manufacturer",
            property_name="label",
        ),
    ),
)


def test_each_item_of_a_candidate_holds_its_causes_from_the_operations_and_the_records_of_the_applied_schema(
    equivalence_base_schema: SchemaBranch,
) -> None:
    builder = _candidate_builder(
        operation_builder=FixedOperationsBuilder(operations=REMOVE_WEIGHT_AND_RELABEL_MANUFACTURER_OPERATIONS),
        applier=SchemaChangeApplier(processor=FixedDerivationsProcessor(derivations=[WEIGHT_FROM_MANUFACTURER_LABEL])),
    )

    from_file = builder.from_schema_root(
        branch_schema=equivalence_base_schema,
        schema_root=_remove_weight_and_relabel_manufacturer(),
        default_branch_schema=equivalence_base_schema,
        clears=SchemaFieldClears(),
    )
    from_operations = builder.from_operations(
        branch_schema=equivalence_base_schema,
        operations=REMOVE_WEIGHT_AND_RELABEL_MANUFACTURER_OPERATIONS,
        default_branch_schema=equivalence_base_schema,
    )

    expected_causes = [
        SchemaItemCause(operation_position=0, cause=SchemaOperationCause.STATED),
        SchemaItemCause(operation_position=1, cause=SchemaOperationCause.DERIVED),
    ]
    for candidate in (from_file, from_operations):
        assert [
            (migration.migration_name, migration.path.get_path(), migration.causes)
            for migration in candidate.validation.migrations
        ] == [("node.attribute.remove", "schema/TestingDevice/weight", expected_causes)]
        assert [
            (constraint.constraint_name, constraint.path.get_path(), constraint.causes)
            for constraint in candidate.validation.constraints
        ] == [("node.attribute.remove", "schema/TestingDevice/weight", expected_causes)]


USER_GIVEN_ID = "3f8d2b61-0c4e-4a97-9b15-7e2a6c0d8f43"
CABLE_KIND = "TestingCable"


def _new_kind_with_an_id() -> SchemaRoot:
    cable = NodeSchema(
        id=USER_GIVEN_ID,
        name="Cable",
        namespace="Testing",
        label="Cable",
        attributes=[AttributeSchema(name="length", kind="Number", optional=True)],
    )
    return SchemaRoot(nodes=[cable])


def _new_attribute_with_an_id() -> SchemaRoot:
    tag = base_node_definition(TestKind.TAG)
    tag.attributes.append(AttributeSchema(id=USER_GIVEN_ID, name="code", kind="Text", optional=True))
    return SchemaRoot(nodes=[tag])


@dataclass(frozen=True)
class UserGivenIdCase:
    name: str
    schema_file: Callable[[], SchemaRoot]
    kind: str
    element_name: str | None
    """The new attribute that the file gives an ID, or `None` when the file gives the new kind an ID."""


@pytest.mark.parametrize(
    "test_case",
    [
        pytest.param(
            UserGivenIdCase(name="new_kind", schema_file=_new_kind_with_an_id, kind=CABLE_KIND, element_name=None),
            id="new_kind",
        ),
        pytest.param(
            UserGivenIdCase(
                name="new_attribute_of_an_existing_kind",
                schema_file=_new_attribute_with_an_id,
                kind=TestKind.TAG,
                element_name="code",
            ),
            id="new_attribute_of_an_existing_kind",
        ),
    ],
)
def test_an_id_that_a_file_gives_a_new_kind_or_attribute_is_left_out(
    equivalence_base_schema: SchemaBranch, test_case: UserGivenIdCase
) -> None:
    candidate = build_schema_candidate_builder().from_schema_root(
        branch_schema=equivalence_base_schema,
        schema_root=test_case.schema_file(),
        default_branch_schema=equivalence_base_schema,
        clears=SchemaFieldClears(),
    )

    kind = candidate.schema.get(name=test_case.kind, duplicate=False)
    target = kind if test_case.element_name is None else kind.get_attribute(name=test_case.element_name)
    assert target.id is None
    assert [operation.operation_type for operation in candidate.operations] == [
        SchemaOperationType.NODE_ADD if test_case.element_name is None else SchemaOperationType.ELEMENT_ADD
    ]


def _make_manufacturer_branch_agnostic() -> SchemaRoot:
    device = base_node_definition(TestKind.DEVICE)
    device.get_attribute(name="manufacturer").branch = BranchSupportType.AGNOSTIC
    return SchemaRoot(nodes=[device])


MANUFACTURER_BRANCH_PATH = SchemaPath(
    path_type=SchemaPathType.ATTRIBUTE,
    schema_kind=TestKind.DEVICE,
    field_name="manufacturer",
    property_name="branch",
)


def test_unsupported_property_change_is_an_error_by_default(equivalence_base_schema: SchemaBranch) -> None:
    candidate = build_schema_candidate_builder().from_schema_root(
        branch_schema=equivalence_base_schema,
        schema_root=_make_manufacturer_branch_agnostic(),
        default_branch_schema=equivalence_base_schema,
        clears=SchemaFieldClears(),
    )

    assert [(error.path, error.error) for error in candidate.validation.errors] == [
        (MANUFACTURER_BRANCH_PATH, UpdateValidationErrorType.NOT_SUPPORTED)
    ]


def test_unsupported_property_change_is_accepted_without_the_update_support_check(
    equivalence_base_schema: SchemaBranch,
) -> None:
    candidate = build_schema_candidate_builder().from_schema_root(
        branch_schema=equivalence_base_schema,
        schema_root=_make_manufacturer_branch_agnostic(),
        default_branch_schema=equivalence_base_schema,
        enforce_update_support=False,
        clears=SchemaFieldClears(),
    )

    assert candidate.validation.errors == []
    assert (candidate.validation.migrations, candidate.validation.constraints) == ([], [])
    device = candidate.schema.get(name=TestKind.DEVICE, duplicate=False)
    assert device.get_attribute(name="manufacturer").branch == BranchSupportType.AGNOSTIC


MAKE_MANUFACTURER_BRANCH_AGNOSTIC_OPERATIONS = [
    SchemaOperation(
        operation_type=SchemaOperationType.ELEMENT_PROPERTY,
        kind=TestKind.DEVICE,
        section=SchemaOperationSection.ATTRIBUTES,
        element_name="manufacturer",
        property_name="branch",
        value=BranchSupportType.AGNOSTIC.value,
    )
]


def test_operations_that_change_an_unsupported_property_are_an_error_by_default(
    equivalence_base_schema: SchemaBranch,
) -> None:
    candidate = build_schema_candidate_builder().from_operations(
        branch_schema=equivalence_base_schema,
        operations=MAKE_MANUFACTURER_BRANCH_AGNOSTIC_OPERATIONS,
        default_branch_schema=equivalence_base_schema,
    )

    assert [(error.path, error.error) for error in candidate.validation.errors] == [
        (MANUFACTURER_BRANCH_PATH, UpdateValidationErrorType.NOT_SUPPORTED)
    ]


def test_operations_that_change_an_unsupported_property_are_accepted_without_the_update_support_check(
    equivalence_base_schema: SchemaBranch,
) -> None:
    candidate = build_schema_candidate_builder().from_operations(
        branch_schema=equivalence_base_schema,
        operations=MAKE_MANUFACTURER_BRANCH_AGNOSTIC_OPERATIONS,
        default_branch_schema=equivalence_base_schema,
        enforce_update_support=False,
    )

    assert candidate.validation.errors == []
    assert (candidate.validation.migrations, candidate.validation.constraints) == ([], [])
    device = candidate.schema.get(name=TestKind.DEVICE, duplicate=False)
    assert device.get_attribute(name="manufacturer").branch == BranchSupportType.AGNOSTIC


REMOVE_WEIGHT_OPERATION = SchemaOperation(
    operation_type=SchemaOperationType.ELEMENT_REMOVE,
    kind=TestKind.DEVICE,
    section=SchemaOperationSection.ATTRIBUTES,
    element_name="weight",
)
MAKE_PART_NUMBER_UNIQUE_OPERATION = SchemaOperation(
    operation_type=SchemaOperationType.ELEMENT_PROPERTY,
    kind=TestKind.DEVICE,
    section=SchemaOperationSection.ATTRIBUTES,
    element_name="part_number",
    property_name="unique",
    value=True,
)
PART_NUMBER_UNIQUE_PATH = "schema/TestingDevice/part_number/unique"
DEVICE_UNIQUENESS_CONSTRAINTS_PATH = "schema/TestingDevice/uniqueness_constraints"
DEVICE_WEIGHT_PATH = "schema/TestingDevice/weight"


@dataclass(frozen=True)
class StoredPositionsCase:
    name: str
    operation_positions: list[int] | None
    removal_position: int
    unique_position: int


STORED_POSITIONS_CASES: list[StoredPositionsCase] = [
    StoredPositionsCase(
        name="without_stored_positions_a_cause_names_the_index_of_its_operation",
        operation_positions=None,
        removal_position=0,
        unique_position=1,
    ),
    StoredPositionsCase(
        name="the_first_and_the_third_of_three_stored_operations",
        operation_positions=[0, 2],
        removal_position=0,
        unique_position=2,
    ),
    StoredPositionsCase(
        name="the_second_and_the_fifth_of_five_stored_operations",
        operation_positions=[1, 4],
        removal_position=1,
        unique_position=4,
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in STORED_POSITIONS_CASES])
def test_each_cause_of_a_candidate_names_the_stored_position_of_its_operation(
    equivalence_base_schema: SchemaBranch, test_case: StoredPositionsCase
) -> None:
    candidate = build_schema_candidate_builder().from_operations(
        branch_schema=equivalence_base_schema,
        operations=[REMOVE_WEIGHT_OPERATION, MAKE_PART_NUMBER_UNIQUE_OPERATION],
        default_branch_schema=equivalence_base_schema,
        operation_positions=test_case.operation_positions,
    )

    removal_causes = [SchemaItemCause(operation_position=test_case.removal_position, cause=SchemaOperationCause.STATED)]
    stated_unique_causes = [
        SchemaItemCause(operation_position=test_case.unique_position, cause=SchemaOperationCause.STATED)
    ]
    derived_unique_causes = [
        SchemaItemCause(operation_position=test_case.unique_position, cause=SchemaOperationCause.DERIVED)
    ]
    assert sorted(
        (migration.migration_name, migration.path.get_path(), migration.causes)
        for migration in candidate.validation.migrations
    ) == [
        ("attribute.unique.update", PART_NUMBER_UNIQUE_PATH, stated_unique_causes),
        ("node.attribute.remove", DEVICE_WEIGHT_PATH, removal_causes),
        ("node.uniqueness_constraints.update", DEVICE_UNIQUENESS_CONSTRAINTS_PATH, derived_unique_causes),
    ]
    assert sorted(
        (constraint.constraint_name, constraint.path.get_path(), constraint.causes)
        for constraint in candidate.validation.constraints
    ) == [
        ("attribute.unique.update", PART_NUMBER_UNIQUE_PATH, stated_unique_causes),
        ("node.attribute.remove", DEVICE_WEIGHT_PATH, removal_causes),
        ("node.uniqueness_constraints.update", DEVICE_UNIQUENESS_CONSTRAINTS_PATH, derived_unique_causes),
    ]
    assert candidate.operations == [REMOVE_WEIGHT_OPERATION, MAKE_PART_NUMBER_UNIQUE_OPERATION]


def test_stored_positions_that_do_not_pair_with_the_operations_are_refused(
    equivalence_base_schema: SchemaBranch,
) -> None:
    with pytest.raises(ValueError, match=r"^2 operations cannot take 1 stored positions$"):
        build_schema_candidate_builder().from_operations(
            branch_schema=equivalence_base_schema,
            operations=[REMOVE_WEIGHT_OPERATION, MAKE_PART_NUMBER_UNIQUE_OPERATION],
            default_branch_schema=equivalence_base_schema,
            operation_positions=[0],
        )


def test_schema_files_merged_into_one_add_an_element_with_only_the_fields_its_file_states(
    equivalence_base_schema: SchemaBranch,
) -> None:
    device = base_node_definition(TestKind.DEVICE)
    device.attributes.append(AttributeSchema(name="color", kind="Text", optional=True))
    unchanged_tag = SchemaRoot(nodes=[base_node_definition(TestKind.TAG)])

    candidate = build_schema_candidate_builder().from_schema_root(
        branch_schema=equivalence_base_schema,
        schema_root=SchemaRoot(nodes=[device]).merge(schema=unchanged_tag),
        default_branch_schema=equivalence_base_schema,
        clears=SchemaFieldClears(),
    )

    assert candidate.operations == [
        SchemaOperation(
            operation_type=SchemaOperationType.ELEMENT_ADD,
            kind=TestKind.DEVICE,
            section=SchemaOperationSection.ATTRIBUTES,
            element_name="color",
            value={"name": "color", "kind": "Text", "optional": True, "order_weight": 1000},
        )
    ]


def test_a_generic_attribute_rename_that_no_inheriting_kind_uses_is_accepted(
    equivalence_base_schema: SchemaBranch,
) -> None:
    candidate = build_schema_candidate_builder().from_schema_root(
        branch_schema=equivalence_base_schema,
        schema_root=SchemaRoot(generics=[_rename_generic_attribute(equivalence_base_schema, "admin_enabled")]),
        default_branch_schema=equivalence_base_schema,
        clears=SchemaFieldClears(),
    )

    assert candidate.validation.errors == []


def _builder_with_recording_applier() -> tuple[SchemaCandidateBuilder, RecordingSchemaChangeApplier]:
    applier = RecordingSchemaChangeApplier(processor=SchemaBranchProcessor())
    builder = _candidate_builder(operation_builder=SchemaOperationBuilder(), applier=applier)
    return builder, applier


def _kept_value(field_path: str, kind: str, field: str) -> SchemaWarning:
    return SchemaWarning(
        type=SchemaWarningType.KEPT_VALUE,
        kinds=[SchemaWarningKind(kind=kind, field=field)],
        message=f"'{field_path}' is not in the file and keeps its stored value, set it to null to remove it",
    )


def test_a_null_on_a_parameter_gives_a_candidate_without_its_value(clearable_values_schema: SchemaBranch) -> None:
    schema_root, clears = schema_file_with_nulls(
        node_file_payload(
            TestKind.DEVICE, attributes=[{"name": "manufacturer", "kind": "Text", "parameters": {"regex": None}}]
        )
    )
    builder, applier = _builder_with_recording_applier()

    candidate = builder.from_schema_root(
        branch_schema=clearable_values_schema,
        schema_root=schema_root,
        default_branch_schema=clearable_values_schema,
        clears=clears,
    )

    manufacturer = candidate.schema.get(name=TestKind.DEVICE, duplicate=False).get_attribute(name="manufacturer")
    assert len(applier.calls) == 1
    assert (manufacturer.parameters.model_dump(include={"regex", "min_length"}), manufacturer.regex) == (
        {"regex": None, "min_length": MANUFACTURER_PARAMETERS["min_length"]},
        None,
    )
    assert candidate.warnings == [
        _kept_value("parameters.max_length", TestKind.DEVICE, "manufacturer"),
        _kept_value("parameters.min_length", TestKind.DEVICE, "manufacturer"),
    ]


def test_a_candidate_built_from_operations_has_no_warnings(equivalence_base_schema: SchemaBranch) -> None:
    candidate = build_schema_candidate_builder().from_operations(
        branch_schema=equivalence_base_schema,
        operations=RELABEL_ATTRIBUTE_OPERATIONS,
        default_branch_schema=equivalence_base_schema,
    )

    assert candidate.warnings == []


def test_the_candidate_holds_the_warnings_of_the_nulls(clearable_values_schema: SchemaBranch) -> None:
    payload = node_file_payload(
        COUNTER_KIND,
        attributes=[{"name": BOUNDS_POOL_ATTRIBUTE, "kind": "NumberPool", "read_only": True, "parameters": None}],
    )
    payload["nodes"].extend(
        node_file_payload(TestKind.DEVICE, human_friendly_id=None, attributes=[{"name": "height", "kind": "Number"}])[
            "nodes"
        ]
    )

    schema_root, clears = schema_file_with_nulls(payload)

    result = build_schema_candidate_builder().from_schema_root(
        branch_schema=clearable_values_schema,
        schema_root=schema_root,
        default_branch_schema=clearable_values_schema,
        clears=clears,
    )

    assert result.warnings == [
        SchemaWarning(
            type=SchemaWarningType.IGNORED_VALUE,
            kinds=[SchemaWarningKind(kind=COUNTER_KIND, field=BOUNDS_POOL_ATTRIBUTE)],
            message=(
                f"The parameters of the NumberPool attribute '{BOUNDS_POOL_ATTRIBUTE}' cannot be cleared, "
                "the submitted value is ignored"
            ),
        ),
        SchemaWarning(
            type=SchemaWarningType.IGNORED_VALUE,
            kinds=[SchemaWarningKind(kind=TestKind.DEVICE, field=None)],
            message="'human_friendly_id' cannot be cleared with null, the submitted value is ignored",
        ),
        SchemaWarning(
            type=SchemaWarningType.KEPT_VALUE,
            kinds=[SchemaWarningKind(kind=TestKind.DEVICE, field="height")],
            message="'default_value' is not in the file and keeps its stored value, set it to null to remove it",
        ),
    ]


@dataclass(frozen=True)
class UnchangedLoadCase:
    name: str
    payload: dict[str, Any]
    expected_warnings: list[SchemaWarning]
    parsed_payload: dict[str, Any] | None = None
    """The file as the load API parses it, when its model defaults state a key that the file leaves out."""


UNCHANGED_LOAD_CASES = [
    UnchangedLoadCase(
        name="ignored_null_on_a_node_field",
        payload=node_file_payload(TestKind.DEVICE, human_friendly_id=None),
        expected_warnings=[
            SchemaWarning(
                type=SchemaWarningType.IGNORED_VALUE,
                kinds=[SchemaWarningKind(kind=TestKind.DEVICE, field=None)],
                message="'human_friendly_id' cannot be cleared with null, the submitted value is ignored",
            )
        ],
    ),
    UnchangedLoadCase(
        name="ignored_null_on_an_attribute_field",
        payload=node_file_payload(TestKind.DEVICE, attributes=[{"name": "name", "kind": "Text", "branch": None}]),
        expected_warnings=[
            SchemaWarning(
                type=SchemaWarningType.IGNORED_VALUE,
                kinds=[SchemaWarningKind(kind=TestKind.DEVICE, field="name")],
                message="'branch' cannot be cleared with null, the submitted value is ignored",
            )
        ],
    ),
    UnchangedLoadCase(
        name="ignored_null_on_the_deprecated_regex",
        payload=node_file_payload(TestKind.SFP, attributes=[{"name": "serial_number", "kind": "Text", "regex": None}]),
        expected_warnings=[
            SchemaWarning(
                type=SchemaWarningType.IGNORED_VALUE,
                kinds=[SchemaWarningKind(kind=TestKind.SFP, field="serial_number")],
                message="'regex' cannot be cleared with null, the submitted value is ignored",
            ),
            _kept_value("parameters.regex", TestKind.SFP, "serial_number"),
        ],
    ),
    UnchangedLoadCase(
        name="empty_parameters",
        payload=node_file_payload(
            TestKind.DEVICE, attributes=[{"name": "manufacturer", "kind": "Text", "parameters": {}}]
        ),
        expected_warnings=[
            _kept_value("parameters.max_length", TestKind.DEVICE, "manufacturer"),
            _kept_value("parameters.min_length", TestKind.DEVICE, "manufacturer"),
            _kept_value("parameters.regex", TestKind.DEVICE, "manufacturer"),
        ],
    ),
    UnchangedLoadCase(
        name="null_on_number_pool_ranges",
        payload=node_file_payload(
            COUNTER_KIND,
            attributes=[
                {"name": RANGES_POOL_ATTRIBUTE, "kind": "NumberPool", "read_only": True, "parameters": {"ranges": None}}
            ],
        ),
        expected_warnings=[
            SchemaWarning(
                type=SchemaWarningType.IGNORED_VALUE,
                kinds=[SchemaWarningKind(kind=COUNTER_KIND, field=RANGES_POOL_ATTRIBUTE)],
                message=(
                    f"The parameters of the NumberPool attribute '{RANGES_POOL_ATTRIBUTE}' cannot be cleared, "
                    "the submitted value is ignored"
                ),
            )
        ],
    ),
    UnchangedLoadCase(
        name="null_on_number_pool_parameters",
        payload=node_file_payload(
            COUNTER_KIND,
            attributes=[{"name": BOUNDS_POOL_ATTRIBUTE, "kind": "NumberPool", "read_only": True, "parameters": None}],
        ),
        expected_warnings=[
            SchemaWarning(
                type=SchemaWarningType.IGNORED_VALUE,
                kinds=[SchemaWarningKind(kind=COUNTER_KIND, field=BOUNDS_POOL_ATTRIBUTE)],
                message=(
                    f"The parameters of the NumberPool attribute '{BOUNDS_POOL_ATTRIBUTE}' cannot be cleared, "
                    "the submitted value is ignored"
                ),
            )
        ],
    ),
    UnchangedLoadCase(
        name="null_on_a_field_that_was_never_set",
        payload=node_file_payload(
            TestKind.DEVICE, attributes=[{"name": "name", "kind": "Text", "default_value": None}]
        ),
        expected_warnings=[],
    ),
    UnchangedLoadCase(
        name="attribute_without_its_optional_key",
        payload=node_file_payload(TestKind.SFP, attributes=[{"name": "part_number", "kind": "Text"}]),
        parsed_payload=node_file_payload(
            TestKind.SFP, attributes=[{"name": "part_number", "kind": "Text", "optional": False}]
        ),
        expected_warnings=[],
    ),
    UnchangedLoadCase(
        name="stored_regex_left_out_of_the_file",
        payload=node_file_payload(TestKind.SFP, attributes=[{"name": "serial_number", "kind": "Text"}]),
        expected_warnings=[_kept_value("parameters.regex", TestKind.SFP, "serial_number")],
    ),
]


@pytest.mark.parametrize("test_case", UNCHANGED_LOAD_CASES, ids=lambda case: case.name)
def test_a_file_whose_nulls_change_nothing_applies_no_operation_and_returns_its_warnings(
    clearable_values_schema: SchemaBranch, test_case: UnchangedLoadCase
) -> None:
    schema_root, clears = schema_file_with_nulls(test_case.payload)
    if test_case.parsed_payload is not None:
        schema_root = SchemaRoot.model_validate(test_case.parsed_payload)
    builder, applier = _builder_with_recording_applier()

    candidate = builder.from_schema_root(
        branch_schema=clearable_values_schema,
        schema_root=schema_root,
        default_branch_schema=clearable_values_schema,
        clears=clears,
    )

    assert applier.calls == []
    assert candidate.operations == []
    assert candidate.validation.diff.all == []
    assert candidate.warnings == test_case.expected_warnings


def _candidate_from_files(branch_schema: SchemaBranch, *payloads: dict[str, Any]) -> SchemaCandidate:
    """Build the candidate of one load of the given schema files, parsed as the load API parses them."""
    files = [SchemaLoadAPI.model_validate(payload) for payload in payloads]
    return build_candidate_from_schemas(
        candidate_builder=build_schema_candidate_builder(),
        branch_schema=branch_schema,
        default_branch_schema=branch_schema,
        schemas=[schema_file.internal_schema for schema_file in files],
        clears=SchemaFieldClearsReader().read(payloads=[schema_file.payload for schema_file in files]),
    )


def _regex(schema: SchemaBranch, kind: str, name: str) -> str | None:
    parameters = schema.get(name=kind, duplicate=False).get_attribute(name=name).parameters
    assert isinstance(parameters, TextAttributeParameters)
    return parameters.regex


def _candidate_attribute(candidate: SchemaCandidate, kind: str, name: str) -> AttributeSchema:
    return candidate.schema.get(name=kind, duplicate=False).get_attribute(name=name)


INTERFACE_NAME_REGEX = "^eth"


@pytest.fixture(scope="module")
def interface_name_regex_schema(equivalence_base_schema: SchemaBranch) -> SchemaBranch:
    """The base schema with a regex on the name attribute of the interface generic.

    Built once for the module, so no test may change it.
    """
    interface = base_generic_definition(TestKind.INTERFACE)
    interface.get_attribute(name="name").parameters = TextAttributeParameters(regex=INTERFACE_NAME_REGEX)
    schema = equivalence_base_schema.duplicate()
    schema.load_schema(schema=SchemaRoot(generics=[interface]))
    schema.process()
    return schema


def test_a_null_regex_on_a_generic_attribute_gives_a_candidate_without_it_on_every_inheriting_node(
    interface_name_regex_schema: SchemaBranch,
) -> None:
    interface = base_generic_definition(TestKind.INTERFACE).model_dump(
        mode="json", exclude_unset=True, exclude={"attributes", "relationships"}
    )
    interface["attributes"] = [{"name": "name", "kind": "Text", "parameters": {"regex": None}}]
    kinds = (TestKind.INTERFACE, TestKind.PHYSICAL_INTERFACE, TestKind.VIRTUAL_INTERFACE)
    regex_before = [_regex(interface_name_regex_schema, kind, "name") for kind in kinds]

    candidate = _candidate_from_files(interface_name_regex_schema, {"version": "1.0", "generics": [interface]})

    assert regex_before == [INTERFACE_NAME_REGEX, INTERFACE_NAME_REGEX, INTERFACE_NAME_REGEX]
    assert [_regex(candidate.schema, kind, "name") for kind in kinds] == [None, None, None]


def test_a_null_regex_gives_a_candidate_without_it_on_the_generated_profile_and_template(
    clearable_values_schema: SchemaBranch,
) -> None:
    kinds = ("ProfileTestingDevice", "TemplateTestingDevice")
    regex_before = [_regex(clearable_values_schema, kind, "manufacturer") for kind in kinds]

    candidate = _candidate_from_files(
        clearable_values_schema,
        node_file_payload(
            TestKind.DEVICE, attributes=[{"name": "manufacturer", "kind": "Text", "parameters": {"regex": None}}]
        ),
    )

    assert regex_before == ["^[A-Z]", "^[A-Z]"]
    assert [_regex(candidate.schema, kind, "manufacturer") for kind in kinds] == [None, None]


@dataclass(frozen=True)
class FileOrderCase:
    name: str
    earlier_regex: str | None
    later_regex: str | None
    expected_regex: str | None


@pytest.mark.parametrize(
    "test_case",
    [
        FileOrderCase(name="value_after_null", earlier_regex=None, later_regex="^b", expected_regex="^b"),
        FileOrderCase(name="null_after_value", earlier_regex="^c", later_regex=None, expected_regex=None),
    ],
    ids=lambda test_case: test_case.name,
)
def test_a_later_file_of_the_same_load_wins_over_an_earlier_one(
    clearable_values_schema: SchemaBranch, test_case: FileOrderCase
) -> None:
    def regex_file(regex: str | None) -> dict[str, Any]:
        return node_file_payload(
            TestKind.SFP, attributes=[{"name": "serial_number", "kind": "Text", "parameters": {"regex": regex}}]
        )

    candidate = _candidate_from_files(
        clearable_values_schema, regex_file(test_case.earlier_regex), regex_file(test_case.later_regex)
    )

    assert _regex(candidate.schema, TestKind.SFP, "serial_number") == test_case.expected_regex


@dataclass(frozen=True)
class RemovedElementCase:
    name: str
    files: list[dict[str, Any]]
    operations: list[tuple[SchemaOperationType, str, str | None]]


DEVICE_ATTRIBUTES_WITH_STORED_VALUES: list[dict[str, Any]] = [
    {"name": "manufacturer", "kind": "Text"},
    {"name": "part_number", "kind": "Text", "read_only": True},
]
MEMBERS_RELATIONSHIP: dict[str, Any] = {
    "name": VIRTUAL_INTERFACE_MEMBERS_RELATIONSHIP,
    "peer": TestKind.PHYSICAL_INTERFACE,
    "kind": "Component",
    "cardinality": "many",
}

REMOVED_ELEMENT_CASES = [
    RemovedElementCase(
        name="attribute_removed_by_a_later_file",
        files=[
            node_file_payload(TestKind.DEVICE, attributes=[{"name": "manufacturer", "kind": "Text"}]),
            node_file_payload(
                TestKind.DEVICE, attributes=[{"name": "manufacturer", "kind": "Text", "state": "absent"}]
            ),
        ],
        operations=[(SchemaOperationType.ELEMENT_REMOVE, TestKind.DEVICE, "manufacturer")],
    ),
    RemovedElementCase(
        name="removed_kind_that_lists_its_attributes",
        files=[node_file_payload(TestKind.DEVICE, state="absent", attributes=DEVICE_ATTRIBUTES_WITH_STORED_VALUES)],
        operations=[(SchemaOperationType.NODE_REMOVE, TestKind.DEVICE, None)],
    ),
    RemovedElementCase(
        name="kind_removed_by_a_later_file",
        files=[
            node_file_payload(TestKind.DEVICE, attributes=DEVICE_ATTRIBUTES_WITH_STORED_VALUES),
            node_file_payload(TestKind.DEVICE, state="absent", attributes=DEVICE_ATTRIBUTES_WITH_STORED_VALUES),
        ],
        operations=[(SchemaOperationType.NODE_REMOVE, TestKind.DEVICE, None)],
    ),
    RemovedElementCase(
        name="removed_kind_that_lists_its_relationship",
        files=[node_file_payload(TestKind.VIRTUAL_INTERFACE, state="absent", relationships=[MEMBERS_RELATIONSHIP])],
        operations=[(SchemaOperationType.NODE_REMOVE, TestKind.VIRTUAL_INTERFACE, None)],
    ),
]


@pytest.mark.parametrize("test_case", REMOVED_ELEMENT_CASES, ids=lambda case: case.name)
def test_a_removed_element_gets_no_kept_value_warning_and_no_other_operation(
    clearable_values_schema: SchemaBranch, test_case: RemovedElementCase
) -> None:
    candidate = _candidate_from_files(clearable_values_schema, *test_case.files)

    assert candidate.warnings == []
    assert [
        (operation.operation_type, operation.kind, operation.element_name) for operation in candidate.operations
    ] == test_case.operations


def test_a_parameter_set_after_null_parameters_keeps_the_other_stored_parameters_and_warns(
    clearable_values_schema: SchemaBranch,
) -> None:
    def manufacturer_file(parameters: dict[str, Any] | None) -> dict[str, Any]:
        return node_file_payload(
            TestKind.DEVICE, attributes=[{"name": "manufacturer", "kind": "Text", "parameters": parameters}]
        )

    candidate = _candidate_from_files(
        clearable_values_schema, manufacturer_file(None), manufacturer_file({"max_length": 30})
    )

    parameters = _candidate_attribute(candidate, TestKind.DEVICE, "manufacturer").parameters
    assert parameters.model_dump(include={"regex", "min_length", "max_length"}) == {
        "regex": "^[A-Z]",
        "min_length": 2,
        "max_length": 30,
    }
    assert candidate.warnings == [
        _kept_value("parameters.min_length", TestKind.DEVICE, "manufacturer"),
        _kept_value("parameters.regex", TestKind.DEVICE, "manufacturer"),
    ]


def test_a_default_value_set_by_an_earlier_file_of_the_same_load_gives_no_kept_value_warning(
    clearable_values_schema: SchemaBranch,
) -> None:
    candidate = _candidate_from_files(
        clearable_values_schema,
        node_file_payload(TestKind.DEVICE, attributes=[{"name": "height", "kind": "Number", "default_value": 2}]),
        node_file_payload(TestKind.DEVICE, attributes=[{"name": "height", "kind": "Number"}]),
    )

    assert _candidate_attribute(candidate, TestKind.DEVICE, "height").default_value == 2
    assert candidate.warnings == []


def test_a_null_default_value_gives_a_candidate_whose_attribute_stays_optional(
    clearable_values_schema: SchemaBranch,
) -> None:
    height_before = clearable_values_schema.get(name=TestKind.DEVICE, duplicate=False).get_attribute(name="height")

    candidate = _candidate_from_files(
        clearable_values_schema,
        node_file_payload(TestKind.DEVICE, attributes=[{"name": "height", "kind": "Number", "default_value": None}]),
    )

    height = _candidate_attribute(candidate, TestKind.DEVICE, "height")
    assert (height_before.default_value, height_before.optional) == (1, True)
    assert (height.default_value, height.optional) == (None, True)
