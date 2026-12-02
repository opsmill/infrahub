from __future__ import annotations

from dataclasses import dataclass, replace
from enum import StrEnum
from typing import TYPE_CHECKING

import pytest

from infrahub.core.constants import (
    SCHEMA_UPDATE_NODE_ATTRIBUTE_ADD,
    SCHEMA_UPDATE_NODE_ATTRIBUTE_REMOVE,
    SCHEMA_UPDATE_NODE_INHERIT_FROM_UPDATE,
    SCHEMA_UPDATE_NODE_RELATIONSHIP_ADD,
    SCHEMA_UPDATE_NODE_RELATIONSHIP_REMOVE,
    SCHEMA_UPDATE_NODE_REMOVE,
    HashableModelState,
    SchemaOperationCause,
    SchemaPathType,
)
from infrahub.core.constants.schema import INHERIT_FROM_PROPERTY
from infrahub.core.models import SchemaItemCause
from infrahub.core.schema import GenericSchema, SchemaRoot, core_models, internal_schema
from infrahub.core.schema.attribute_schema import TextAttributeSchema
from infrahub.core.schema.derivation import SchemaValueRef
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.schema_change.candidate import SchemaCandidateBuilder
from infrahub.core.schema_change.candidate_comparer import SchemaCandidateComparer
from infrahub.core.schema_change.cause_linker import SchemaCauseLinker
from infrahub.core.schema_change.enums import SchemaOperationType
from infrahub.core.schema_change.factory import build_schema_candidate_builder
from infrahub.core.schema_change.operation_builder import SchemaOperationBuilder
from infrahub.core.schema_change.validation_refusal import ValidationRefusalRenderer
from infrahub.core.validators.model import SchemaViolation
from infrahub.core.validators.models.validate_migration import SchemaValidatorPathResponseData
from tests.unit.core.schema_change.cause_matrix_cases import (
    CAUSE_MATRIX_PAIRS,
    DEVICE_KIND,
    EQUIPMENT_KIND,
    GENERIC_CONTEXT,
    LEGACY_CODE_ATTRIBUTE,
    MATRIX_CONTEXTS,
    MATRIX_NAMESPACE,
    NAME_ATTRIBUTE,
    NO_HUMAN_FRIENDLY_ID_CONTEXT,
    NODE_CONTEXT,
    ROLE_ATTRIBUTE,
    SERIAL_ATTRIBUTE,
    SPARE_KIND,
    CauseMatrixPair,
    MatrixContext,
    MatrixFile,
)
from tests.unit.core.schema_change.helpers import FixedDerivationsApplier, ProcessingRunRecordingApplier

if TYPE_CHECKING:
    from collections.abc import Callable

    from infrahub.core.models import SchemaDiff, SchemaUpdateConstraintInfo
    from infrahub.core.path import SchemaPath
    from infrahub.core.schema_change.applier import SchemaChangeApplier
    from infrahub.core.schema_change.candidate import SchemaCandidate
    from infrahub.core.schema_change.operations import SchemaOperation
    from tests.unit.core.schema_change.helpers import ProcessingRun


class ItemType(StrEnum):
    MIGRATION = "migration"
    VALIDATION = "validation"


@dataclass(frozen=True)
class CandidateItem:
    item_type: ItemType
    name: str
    schema_path: str


def find_items_without_cause(candidate: SchemaCandidate) -> list[CandidateItem]:
    """Return the migrations, then the validations, of a candidate that no operation of its schema change caused."""
    return [
        *(
            CandidateItem(
                item_type=ItemType.MIGRATION, name=migration.migration_name, schema_path=migration.path.get_path()
            )
            for migration in candidate.validation.migrations
            if not migration.causes
        ),
        *(
            CandidateItem(
                item_type=ItemType.VALIDATION, name=constraint.constraint_name, schema_path=constraint.path.get_path()
            )
            for constraint in candidate.validation.constraints
            if not constraint.causes
        ),
    ]


ELEMENT_ITEM_NAMES = frozenset(
    {
        SCHEMA_UPDATE_NODE_ATTRIBUTE_ADD,
        SCHEMA_UPDATE_NODE_RELATIONSHIP_ADD,
        SCHEMA_UPDATE_NODE_ATTRIBUTE_REMOVE,
        SCHEMA_UPDATE_NODE_RELATIONSHIP_REMOVE,
    }
)


def _item_value(name: str, path: SchemaPath) -> SchemaValueRef:
    # The path of these items names the kind or the element, not the property that they act on.
    if name == SCHEMA_UPDATE_NODE_REMOVE:
        return SchemaValueRef(kind=path.schema_kind, path_type=SchemaPathType.NODE)
    if name == SCHEMA_UPDATE_NODE_INHERIT_FROM_UPDATE:
        return SchemaValueRef(kind=path.schema_kind, path_type=SchemaPathType.NODE, property_name=INHERIT_FROM_PROPERTY)
    if name in ELEMENT_ITEM_NAMES:
        return SchemaValueRef(kind=path.schema_kind, path_type=path.path_type, element_name=path.field_name)
    if path.path_type == SchemaPathType.NODE:
        return SchemaValueRef(kind=path.schema_kind, path_type=SchemaPathType.NODE, property_name=path.property_name)
    return SchemaValueRef(
        kind=path.schema_kind,
        path_type=path.path_type,
        element_name=path.field_name,
        property_name=path.property_name,
    )


@dataclass(frozen=True)
class _ItemOfProcessing:
    item: CandidateItem
    value: SchemaValueRef


def _items_of_processing(*, processing_run: ProcessingRun, load_diff: SchemaDiff) -> list[_ItemOfProcessing]:
    # The load gives a kind that it adds no item, and a kind that it removes is absent before processing as after it.
    kinds_added_or_removed = {*load_diff.added, *load_diff.removed}
    unprocessed_schema = processing_run.unprocessed_schema
    diff = unprocessed_schema.diff(other=processing_run.processed_schema)
    validation = unprocessed_schema.validate_update(other=processing_run.processed_schema, diff=diff)
    items = [
        *((ItemType.MIGRATION, migration.migration_name, migration.path) for migration in validation.migrations),
        *((ItemType.VALIDATION, constraint.constraint_name, constraint.path) for constraint in validation.constraints),
    ]
    return [
        _ItemOfProcessing(
            item=CandidateItem(item_type=item_type, name=name, schema_path=path.get_path()),
            value=_item_value(name=name, path=path),
        )
        for item_type, name, path in items
        if path.schema_kind not in kinds_added_or_removed
    ]


def find_items_changed_by_processing(*, processing_run: ProcessingRun, load_diff: SchemaDiff) -> list[CandidateItem]:
    """Return the migrations, then the validations, of the values that processing changed after the operations."""
    return [item.item for item in _items_of_processing(processing_run=processing_run, load_diff=load_diff)]


def find_items_changed_by_processing_without_record(
    *, processing_run: ProcessingRun, load_diff: SchemaDiff
) -> list[CandidateItem]:
    """Return the items of the values that processing changed after the operations and that no record of the run derives.

    An item names no entry of a list, so a record of any entry of its property derives its value.
    """
    derived_values = {replace(derivation.derived, entry=None) for derivation in processing_run.derivations}
    return [
        item.item
        for item in _items_of_processing(processing_run=processing_run, load_diff=load_diff)
        if item.value not in derived_values
    ]


@pytest.fixture(scope="session")
def cause_matrix_base_schemas() -> dict[str, SchemaBranch]:
    """The processed internal and core schema with the kinds of one context, with IDs, by context name.

    Built once for the session, so no test may change them.
    """
    base_schemas: dict[str, SchemaBranch] = {}
    for context in MATRIX_CONTEXTS:
        schema = SchemaBranch(cache={}, name="main")
        for schema_root in (SchemaRoot(**internal_schema), SchemaRoot(**core_models)):
            schema_root.generate_uuid()
            schema.load_schema(schema=schema_root)
        schema.load_schema(schema=context.base_schema_file())
        schema.process()
        base_schemas[context.name] = schema
    return base_schemas


def _build_candidate_builder(applier: SchemaChangeApplier) -> SchemaCandidateBuilder:
    return SchemaCandidateBuilder(
        operation_builder=SchemaOperationBuilder(),
        applier=applier,
        comparer=SchemaCandidateComparer(),
        linker=SchemaCauseLinker(),
    )


@dataclass(frozen=True)
class MatrixRun:
    candidate: SchemaCandidate
    processing_runs: list[ProcessingRun]


@pytest.fixture(scope="module", params=[pytest.param(pair, id=pair.name) for pair in CAUSE_MATRIX_PAIRS])
def matrix_run(request: pytest.FixtureRequest, cause_matrix_base_schemas: dict[str, SchemaBranch]) -> MatrixRun:
    """The candidate of one pair of the matrix and its processing run, built once for every test of the pair.

    Raises:
        TypeError: When the parameter is not a pair of the matrix.

    """
    pair = request.param
    if not isinstance(pair, CauseMatrixPair):
        raise TypeError(f"{pair!r} is not a pair of the matrix")
    base_schema = cause_matrix_base_schemas[pair.context.name]
    applier = ProcessingRunRecordingApplier()

    candidate = _build_candidate_builder(applier=applier).from_schema_root(
        branch_schema=base_schema, schema_root=pair.schema_file(), default_branch_schema=base_schema
    )
    return MatrixRun(candidate=candidate, processing_runs=applier.processing_runs)


def test_every_migration_and_validation_of_a_schema_change_has_a_cause(matrix_run: MatrixRun) -> None:
    assert len(matrix_run.candidate.operations) > 0, "the change of the case gives no operation in this context"
    assert find_items_without_cause(matrix_run.candidate) == []


def test_every_value_with_an_item_that_processing_changes_is_derived_by_a_record(matrix_run: MatrixRun) -> None:
    assert len(matrix_run.processing_runs) == 1
    assert (
        find_items_changed_by_processing_without_record(
            processing_run=matrix_run.processing_runs[0], load_diff=matrix_run.candidate.validation.diff
        )
        == []
    )


FAILING_NODE_MESSAGE = "Node sw1 is not compliant."
CAUSES_PREFIXES = ("Cause: ", "Causes: ")


@dataclass(frozen=True)
class RefusalLine:
    name: str
    schema_path: str
    line: str

    @property
    def causes_text(self) -> str:
        """The part of the line after the validation and its target."""
        return self.line.partition(" failed. ")[2]


def _refusal_line(candidate: SchemaCandidate, constraint: SchemaUpdateConstraintInfo) -> RefusalLine:
    refusal = ValidationRefusalRenderer().render(
        responses=[
            SchemaValidatorPathResponseData(
                constraint_name=constraint.constraint_name,
                schema_path=constraint.path,
                violations=[
                    SchemaViolation(
                        node_id="sw1",
                        node_kind=constraint.path.schema_kind,
                        display_label="sw1",
                        full_display_label="sw1",
                        message=FAILING_NODE_MESSAGE,
                    )
                ],
            )
        ],
        constraints=candidate.validation.constraints,
        operations=candidate.operations,
    )
    assert refusal is not None
    return RefusalLine(
        name=constraint.constraint_name,
        schema_path=constraint.path.get_path(),
        line=refusal.removesuffix(f"\n{FAILING_NODE_MESSAGE}"),
    )


def refusal_lines(candidate: SchemaCandidate) -> list[RefusalLine]:
    """Return the line that a refusal starts each validation of a candidate with, when the validation fails."""
    return [
        _refusal_line(candidate=candidate, constraint=constraint) for constraint in candidate.validation.constraints
    ]


def _names_the_operation(text: str, operation: SchemaOperation) -> bool:
    names = [operation.kind, *(f"'{name}'" for name in (operation.element_name, operation.property_name) if name)]
    return all(name in text for name in names)


def find_refusal_lines_without_their_operations(candidate: SchemaCandidate) -> list[RefusalLine]:
    """Return the refusal lines of the validations of a candidate that do not name each operation that caused them."""
    lines: list[RefusalLine] = []
    for constraint in candidate.validation.constraints:
        line = _refusal_line(candidate=candidate, constraint=constraint)
        operations = [candidate.operations[cause.operation_position] for cause in constraint.causes]
        if not line.causes_text.startswith(CAUSES_PREFIXES) or not all(
            _names_the_operation(text=line.causes_text, operation=operation) for operation in operations
        ):
            lines.append(line)
    return lines


def test_the_refusal_line_of_every_validation_of_a_schema_change_names_an_operation_of_the_load(
    matrix_run: MatrixRun,
) -> None:
    assert find_refusal_lines_without_their_operations(matrix_run.candidate) == []


ASSET_TAG_ATTRIBUTE = "asset_tag"
HOSTNAME_ATTRIBUTE = "hostname"
LABEL_ATTRIBUTE = "label"
BAY_ATTRIBUTE = "bay"
MOUNTED_NAME = "Mounted"
MOUNTED_KIND = f"{MATRIX_NAMESPACE}{MOUNTED_NAME}"
DEVICE_LABEL = "Network device"


def _make_serial_unique(schema_file: MatrixFile) -> None:
    schema_file.subject.get_attribute(name=SERIAL_ATTRIBUTE).unique = True


def test_an_item_derived_by_processing_has_no_cause_in_a_candidate_built_with_no_record(
    cause_matrix_base_schemas: dict[str, SchemaBranch],
) -> None:
    base_schema = cause_matrix_base_schemas[NODE_CONTEXT.name]
    schema_file = MatrixFile(root=NODE_CONTEXT.schema_file(), context=NODE_CONTEXT)
    _make_serial_unique(schema_file)

    candidate = _build_candidate_builder(applier=FixedDerivationsApplier(derivations=[])).from_schema_root(
        branch_schema=base_schema, schema_root=schema_file.root, default_branch_schema=base_schema
    )

    assert find_items_without_cause(candidate) == [
        CandidateItem(
            item_type=ItemType.MIGRATION,
            name="node.uniqueness_constraints.update",
            schema_path="schema/MatrixDevice/uniqueness_constraints",
        ),
        CandidateItem(
            item_type=ItemType.VALIDATION,
            name="node.uniqueness_constraints.update",
            schema_path="schema/MatrixDevice/uniqueness_constraints",
        ),
    ]


def test_the_items_that_processing_changes_are_those_of_the_values_it_derives(
    cause_matrix_base_schemas: dict[str, SchemaBranch],
) -> None:
    base_schema = cause_matrix_base_schemas[NODE_CONTEXT.name]
    schema_file = MatrixFile(root=NODE_CONTEXT.schema_file(), context=NODE_CONTEXT)
    _make_serial_unique(schema_file)
    applier = ProcessingRunRecordingApplier()

    candidate = _build_candidate_builder(applier=applier).from_schema_root(
        branch_schema=base_schema, schema_root=schema_file.root, default_branch_schema=base_schema
    )

    assert len(applier.processing_runs) == 1
    assert find_items_changed_by_processing(
        processing_run=applier.processing_runs[0], load_diff=candidate.validation.diff
    ) == [
        CandidateItem(
            item_type=ItemType.MIGRATION,
            name="node.uniqueness_constraints.update",
            schema_path="schema/MatrixDevice/uniqueness_constraints",
        ),
        CandidateItem(
            item_type=ItemType.VALIDATION,
            name="node.uniqueness_constraints.update",
            schema_path="schema/MatrixDevice/uniqueness_constraints",
        ),
    ]


@dataclass(frozen=True)
class OperationTarget:
    operation_type: SchemaOperationType
    kind: str
    element_name: str | None = None
    property_name: str | None = None


@dataclass(frozen=True)
class ItemCauses:
    item_type: ItemType
    name: str
    schema_path: str
    causes: list[SchemaItemCause]


def _operation_targets(candidate: SchemaCandidate) -> list[OperationTarget]:
    return [
        OperationTarget(
            operation_type=operation.operation_type,
            kind=operation.kind,
            element_name=operation.element_name,
            property_name=operation.property_name,
        )
        for operation in candidate.operations
    ]


def _sorted_item_causes(items: list[ItemCauses]) -> list[ItemCauses]:
    return sorted(items, key=lambda item: (item.item_type, item.name, item.schema_path))


def _item_causes(candidate: SchemaCandidate) -> list[ItemCauses]:
    return _sorted_item_causes(
        [
            *(
                ItemCauses(
                    item_type=ItemType.MIGRATION,
                    name=migration.migration_name,
                    schema_path=migration.path.get_path(),
                    causes=migration.causes,
                )
                for migration in candidate.validation.migrations
            ),
            *(
                ItemCauses(
                    item_type=ItemType.VALIDATION,
                    name=constraint.constraint_name,
                    schema_path=constraint.path.get_path(),
                    causes=constraint.causes,
                )
                for constraint in candidate.validation.constraints
            ),
        ]
    )


def _stated(position: int) -> SchemaItemCause:
    return SchemaItemCause(operation_position=position, cause=SchemaOperationCause.STATED)


def _derived(position: int) -> SchemaItemCause:
    return SchemaItemCause(operation_position=position, cause=SchemaOperationCause.DERIVED)


def _migration_and_validation(*, name: str, schema_path: str, causes: list[SchemaItemCause]) -> list[ItemCauses]:
    return [
        ItemCauses(item_type=ItemType.MIGRATION, name=name, schema_path=schema_path, causes=causes),
        ItemCauses(item_type=ItemType.VALIDATION, name=name, schema_path=schema_path, causes=causes),
    ]


def _relabel_and_identify_by_serial(schema_file: MatrixFile) -> None:
    subject = schema_file.subject
    subject.label = DEVICE_LABEL
    subject.human_friendly_id = [f"{SERIAL_ATTRIBUTE}__value"]


def _constrain_name_and_make_role_unique(schema_file: MatrixFile) -> None:
    subject = schema_file.subject
    subject.uniqueness_constraints = [[f"{NAME_ATTRIBUTE}__value"]]
    subject.get_attribute(name=ROLE_ATTRIBUTE).unique = True


def _add_asset_tag(schema_file: MatrixFile) -> None:
    schema_file.subject.attributes.append(TextAttributeSchema(name=ASSET_TAG_ATTRIBUTE, kind="Text", optional=True))


def _add_unique_asset_tag(schema_file: MatrixFile) -> None:
    schema_file.subject.attributes.append(
        TextAttributeSchema(name=ASSET_TAG_ATTRIBUTE, kind="Text", optional=True, unique=True)
    )


def _add_new_generic_to_inherit_from(schema_file: MatrixFile) -> None:
    schema_file.root.generics.append(
        GenericSchema(
            name=MOUNTED_NAME,
            namespace=MATRIX_NAMESPACE,
            generate_profile=False,
            attributes=[TextAttributeSchema(name=BAY_ATTRIBUTE, kind="Text", optional=True)],
        )
    )
    node = schema_file.node
    node.inherit_from = [*node.inherit_from, MOUNTED_KIND]


def _add_existing_generic_to_inherit_from(schema_file: MatrixFile) -> None:
    node = schema_file.node
    node.inherit_from = [*node.inherit_from, SPARE_KIND]


def _add_asset_tag_named_in_uniqueness_constraints(schema_file: MatrixFile) -> None:
    _add_asset_tag(schema_file)
    schema_file.subject.uniqueness_constraints = [[f"{ASSET_TAG_ATTRIBUTE}__value"]]


def _rename_the_attribute_of_the_human_friendly_id(schema_file: MatrixFile) -> None:
    subject = schema_file.subject
    subject.get_attribute(name=NAME_ATTRIBUTE).name = HOSTNAME_ATTRIBUTE
    subject.human_friendly_id = [f"{HOSTNAME_ATTRIBUTE}__value"]


def _remove_the_attribute_of_the_human_friendly_id(schema_file: MatrixFile) -> None:
    subject = schema_file.subject
    subject.get_attribute(name=NAME_ATTRIBUTE).state = HashableModelState.ABSENT
    subject.human_friendly_id = []


def _remove_role(schema_file: MatrixFile) -> None:
    schema_file.subject.get_attribute(name=ROLE_ATTRIBUTE).state = HashableModelState.ABSENT


@dataclass(frozen=True)
class ExactCausesCase:
    name: str
    context: MatrixContext
    change: Callable[[MatrixFile], None]
    expected_operations: list[OperationTarget]
    expected_items: list[ItemCauses]


EXACT_CAUSES_CASES: list[ExactCausesCase] = [
    ExactCausesCase(
        name="unique_set_on_an_attribute",
        context=NODE_CONTEXT,
        change=_make_serial_unique,
        expected_operations=[
            OperationTarget(
                operation_type=SchemaOperationType.ELEMENT_PROPERTY,
                kind=DEVICE_KIND,
                element_name=SERIAL_ATTRIBUTE,
                property_name="unique",
            )
        ],
        expected_items=[
            *_migration_and_validation(
                name="attribute.unique.update", schema_path="schema/MatrixDevice/serial/unique", causes=[_stated(0)]
            ),
            *_migration_and_validation(
                name="node.uniqueness_constraints.update",
                schema_path="schema/MatrixDevice/uniqueness_constraints",
                causes=[_derived(0)],
            ),
        ],
    ),
    ExactCausesCase(
        name="label_and_human_friendly_id_changed",
        context=NODE_CONTEXT,
        change=_relabel_and_identify_by_serial,
        expected_operations=[
            OperationTarget(
                operation_type=SchemaOperationType.NODE_PROPERTY, kind=DEVICE_KIND, property_name="human_friendly_id"
            ),
            OperationTarget(operation_type=SchemaOperationType.NODE_PROPERTY, kind=DEVICE_KIND, property_name="label"),
        ],
        expected_items=[
            *_migration_and_validation(
                name="attribute.unique.update", schema_path="schema/MatrixDevice/serial/unique", causes=[_derived(0)]
            ),
            *_migration_and_validation(
                name="node.uniqueness_constraints.update",
                schema_path="schema/MatrixDevice/uniqueness_constraints",
                causes=[_derived(0)],
            ),
        ],
    ),
    ExactCausesCase(
        name="uniqueness_constraints_set_and_unique_set_on_another_attribute",
        context=NO_HUMAN_FRIENDLY_ID_CONTEXT,
        change=_constrain_name_and_make_role_unique,
        expected_operations=[
            OperationTarget(
                operation_type=SchemaOperationType.NODE_PROPERTY,
                kind=DEVICE_KIND,
                property_name="uniqueness_constraints",
            ),
            OperationTarget(
                operation_type=SchemaOperationType.ELEMENT_PROPERTY,
                kind=DEVICE_KIND,
                element_name=ROLE_ATTRIBUTE,
                property_name="unique",
            ),
        ],
        expected_items=[
            *_migration_and_validation(
                name="attribute.unique.update", schema_path="schema/MatrixDevice/name/unique", causes=[_derived(0)]
            ),
            *_migration_and_validation(
                name="attribute.unique.update", schema_path="schema/MatrixDevice/role/unique", causes=[_stated(1)]
            ),
            *_migration_and_validation(
                name="node.uniqueness_constraints.update",
                schema_path="schema/MatrixDevice/uniqueness_constraints",
                causes=[_stated(0), _derived(1)],
            ),
        ],
    ),
    ExactCausesCase(
        name="attribute_added_to_a_generic_that_a_node_inherits_from",
        context=GENERIC_CONTEXT,
        change=_add_asset_tag,
        expected_operations=[
            OperationTarget(
                operation_type=SchemaOperationType.ELEMENT_ADD, kind=EQUIPMENT_KIND, element_name=ASSET_TAG_ATTRIBUTE
            )
        ],
        expected_items=[
            *_migration_and_validation(
                name="node.attribute.add", schema_path="schema/MatrixDevice/asset_tag", causes=[_derived(0)]
            ),
            *_migration_and_validation(
                name="node.attribute.add", schema_path="schema/MatrixEquipment/asset_tag", causes=[_stated(0)]
            ),
        ],
    ),
    ExactCausesCase(
        name="attribute_added_with_unique",
        context=NODE_CONTEXT,
        change=_add_unique_asset_tag,
        expected_operations=[
            OperationTarget(
                operation_type=SchemaOperationType.ELEMENT_ADD, kind=DEVICE_KIND, element_name=ASSET_TAG_ATTRIBUTE
            )
        ],
        expected_items=[
            *_migration_and_validation(
                name="node.attribute.add", schema_path="schema/MatrixDevice/asset_tag", causes=[_stated(0)]
            ),
            *_migration_and_validation(
                name="node.uniqueness_constraints.update",
                schema_path="schema/MatrixDevice/uniqueness_constraints",
                causes=[_derived(0)],
            ),
        ],
    ),
    ExactCausesCase(
        name="new_generic_with_an_attribute_adopted_by_a_node",
        context=NODE_CONTEXT,
        change=_add_new_generic_to_inherit_from,
        expected_operations=[
            OperationTarget(
                operation_type=SchemaOperationType.NODE_PROPERTY, kind=DEVICE_KIND, property_name="inherit_from"
            ),
            OperationTarget(operation_type=SchemaOperationType.NODE_ADD, kind=MOUNTED_KIND),
        ],
        expected_items=[
            *_migration_and_validation(
                name="node.attribute.add", schema_path="schema/MatrixDevice/bay", causes=[_derived(0), _derived(1)]
            ),
            *_migration_and_validation(
                name="node.inherit_from.update", schema_path="schema/MatrixDevice", causes=[_stated(0)]
            ),
            ItemCauses(
                item_type=ItemType.VALIDATION,
                name="node.inherit_from.update",
                schema_path="schema/MatrixDevice/inherit_from",
                causes=[_stated(0)],
            ),
        ],
    ),
    ExactCausesCase(
        name="existing_generic_adopted_by_a_node",
        context=NODE_CONTEXT,
        change=_add_existing_generic_to_inherit_from,
        expected_operations=[
            OperationTarget(
                operation_type=SchemaOperationType.NODE_PROPERTY, kind=DEVICE_KIND, property_name="inherit_from"
            )
        ],
        expected_items=[
            *_migration_and_validation(
                name="node.attribute.add", schema_path="schema/MatrixDevice/spare_note", causes=[_derived(0)]
            ),
            *_migration_and_validation(
                name="node.inherit_from.update", schema_path="schema/MatrixDevice", causes=[_stated(0)]
            ),
            ItemCauses(
                item_type=ItemType.VALIDATION,
                name="node.inherit_from.update",
                schema_path="schema/MatrixDevice/inherit_from",
                causes=[_stated(0)],
            ),
        ],
    ),
    ExactCausesCase(
        name="attribute_added_and_named_in_uniqueness_constraints",
        context=NODE_CONTEXT,
        change=_add_asset_tag_named_in_uniqueness_constraints,
        expected_operations=[
            OperationTarget(
                operation_type=SchemaOperationType.NODE_PROPERTY,
                kind=DEVICE_KIND,
                property_name="uniqueness_constraints",
            ),
            OperationTarget(
                operation_type=SchemaOperationType.ELEMENT_ADD, kind=DEVICE_KIND, element_name=ASSET_TAG_ATTRIBUTE
            ),
        ],
        expected_items=[
            *_migration_and_validation(
                name="node.attribute.add", schema_path="schema/MatrixDevice/asset_tag", causes=[_stated(1)]
            ),
            *_migration_and_validation(
                name="node.uniqueness_constraints.update",
                schema_path="schema/MatrixDevice/uniqueness_constraints",
                causes=[_stated(0)],
            ),
        ],
    ),
    ExactCausesCase(
        name="attribute_named_by_the_path_properties_renamed",
        context=NODE_CONTEXT,
        change=_rename_the_attribute_of_the_human_friendly_id,
        expected_operations=[
            OperationTarget(
                operation_type=SchemaOperationType.NODE_PROPERTY, kind=DEVICE_KIND, property_name="human_friendly_id"
            ),
            OperationTarget(
                operation_type=SchemaOperationType.ELEMENT_PROPERTY,
                kind=DEVICE_KIND,
                element_name=NAME_ATTRIBUTE,
                property_name="name",
            ),
        ],
        expected_items=[
            *_migration_and_validation(
                name="attribute.name.update", schema_path="schema/MatrixDevice/hostname/name", causes=[_stated(1)]
            ),
            *_migration_and_validation(
                name="node.uniqueness_constraints.update",
                schema_path="schema/MatrixDevice/uniqueness_constraints",
                causes=[_derived(1)],
            ),
        ],
    ),
    ExactCausesCase(
        name="attribute_named_by_the_path_properties_removed",
        context=NODE_CONTEXT,
        change=_remove_the_attribute_of_the_human_friendly_id,
        expected_operations=[
            OperationTarget(
                operation_type=SchemaOperationType.ELEMENT_REMOVE, kind=DEVICE_KIND, element_name=NAME_ATTRIBUTE
            ),
            OperationTarget(
                operation_type=SchemaOperationType.NODE_PROPERTY, kind=DEVICE_KIND, property_name="human_friendly_id"
            ),
        ],
        expected_items=[
            *_migration_and_validation(
                name="node.attribute.remove", schema_path="schema/MatrixDevice/name", causes=[_stated(0)]
            ),
            *_migration_and_validation(
                name="node.uniqueness_constraints.update",
                schema_path="schema/MatrixDevice/uniqueness_constraints",
                causes=[_derived(0)],
            ),
        ],
    ),
    ExactCausesCase(
        name="attribute_of_an_inherited_uniqueness_constraint_removed_from_the_generic",
        context=GENERIC_CONTEXT,
        change=_remove_role,
        expected_operations=[
            OperationTarget(
                operation_type=SchemaOperationType.ELEMENT_REMOVE, kind=EQUIPMENT_KIND, element_name=ROLE_ATTRIBUTE
            ),
        ],
        expected_items=[
            *_migration_and_validation(
                name="attribute.unique.update", schema_path="schema/MatrixEquipment/serial/unique", causes=[_derived(0)]
            ),
            *_migration_and_validation(
                name="node.attribute.remove", schema_path="schema/MatrixEquipment/role", causes=[_stated(0)]
            ),
            *_migration_and_validation(
                name="node.uniqueness_constraints.update",
                schema_path="schema/MatrixDevice/uniqueness_constraints",
                causes=[_derived(0)],
            ),
            *_migration_and_validation(
                name="node.uniqueness_constraints.update",
                schema_path="schema/MatrixEquipment/uniqueness_constraints",
                causes=[_derived(0)],
            ),
        ],
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(case, id=case.name) for case in EXACT_CAUSES_CASES])
def test_each_item_of_a_schema_change_has_its_exact_causes(
    test_case: ExactCausesCase, cause_matrix_base_schemas: dict[str, SchemaBranch]
) -> None:
    base_schema = cause_matrix_base_schemas[test_case.context.name]
    schema_file = MatrixFile(root=test_case.context.schema_file(), context=test_case.context)
    test_case.change(schema_file)

    candidate = build_schema_candidate_builder().from_schema_root(
        branch_schema=base_schema, schema_root=schema_file.root, default_branch_schema=base_schema
    )

    assert _operation_targets(candidate) == test_case.expected_operations
    assert _item_causes(candidate) == _sorted_item_causes(test_case.expected_items)


def test_an_item_that_no_operation_of_the_load_explains_has_no_cause(
    cause_matrix_base_schemas: dict[str, SchemaBranch],
) -> None:
    # A branch schema that an earlier version of processing built can lack a value that processing derives today.
    branch_schema = cause_matrix_base_schemas[NODE_CONTEXT.name].duplicate()
    device = branch_schema.get(name=DEVICE_KIND)
    assert device.uniqueness_constraints == [[f"{NAME_ATTRIBUTE}__value"]]
    device.uniqueness_constraints = None
    branch_schema.set(name=DEVICE_KIND, schema=device)
    schema_file = MatrixFile(root=NODE_CONTEXT.schema_file(), context=NODE_CONTEXT)
    schema_file.subject.label = DEVICE_LABEL

    candidate = build_schema_candidate_builder().from_schema_root(
        branch_schema=branch_schema, schema_root=schema_file.root, default_branch_schema=branch_schema
    )

    assert _operation_targets(candidate) == [
        OperationTarget(operation_type=SchemaOperationType.NODE_PROPERTY, kind=DEVICE_KIND, property_name="label")
    ]
    assert _item_causes(candidate) == _sorted_item_causes(
        _migration_and_validation(
            name="node.uniqueness_constraints.update",
            schema_path="schema/MatrixDevice/uniqueness_constraints",
            causes=[],
        )
    )


def test_a_rename_that_one_uniqueness_constraint_names_is_no_cause_of_the_change_of_another(
    cause_matrix_base_schemas: dict[str, SchemaBranch],
) -> None:
    branch_schema = cause_matrix_base_schemas[NODE_CONTEXT.name].duplicate()
    device = branch_schema.get(name=DEVICE_KIND)
    device.uniqueness_constraints = [
        [f"{SERIAL_ATTRIBUTE}__value", f"{LEGACY_CODE_ATTRIBUTE}__value"],
        [f"{NAME_ATTRIBUTE}__value"],
    ]
    branch_schema.set(name=DEVICE_KIND, schema=device)
    schema_file = MatrixFile(root=NODE_CONTEXT.schema_file(), context=NODE_CONTEXT)
    subject = schema_file.subject
    subject.get_attribute(name=SERIAL_ATTRIBUTE).state = HashableModelState.ABSENT
    subject.get_attribute(name=NAME_ATTRIBUTE).name = LABEL_ATTRIBUTE
    subject.human_friendly_id = [f"{LABEL_ATTRIBUTE}__value"]

    candidate = build_schema_candidate_builder().from_schema_root(
        branch_schema=branch_schema, schema_root=schema_file.root, default_branch_schema=branch_schema
    )

    assert _operation_targets(candidate) == [
        OperationTarget(
            operation_type=SchemaOperationType.ELEMENT_REMOVE, kind=DEVICE_KIND, element_name=SERIAL_ATTRIBUTE
        ),
        OperationTarget(
            operation_type=SchemaOperationType.NODE_PROPERTY, kind=DEVICE_KIND, property_name="human_friendly_id"
        ),
        OperationTarget(
            operation_type=SchemaOperationType.ELEMENT_PROPERTY,
            kind=DEVICE_KIND,
            element_name=NAME_ATTRIBUTE,
            property_name="name",
        ),
    ]
    assert _item_causes(candidate) == _sorted_item_causes(
        [
            *_migration_and_validation(
                name="attribute.name.update", schema_path="schema/MatrixDevice/label/name", causes=[_stated(2)]
            ),
            *_migration_and_validation(
                name="attribute.unique.update",
                schema_path="schema/MatrixDevice/legacy_code/unique",
                causes=[_derived(0)],
            ),
            *_migration_and_validation(
                name="node.attribute.remove", schema_path="schema/MatrixDevice/serial", causes=[_stated(0)]
            ),
            *_migration_and_validation(
                name="node.uniqueness_constraints.update",
                schema_path="schema/MatrixDevice/uniqueness_constraints",
                causes=[_derived(0), _derived(2)],
            ),
        ]
    )


def test_the_refusal_line_of_a_regex_stated_outside_parameters_names_the_change_of_parameters_regex(
    cause_matrix_base_schemas: dict[str, SchemaBranch],
) -> None:
    pair = next(pair for pair in CAUSE_MATRIX_PAIRS if pair.name == f"attribute_regex-{NODE_CONTEXT.name}")
    base_schema = cause_matrix_base_schemas[pair.context.name]

    candidate = build_schema_candidate_builder().from_schema_root(
        branch_schema=base_schema, schema_root=pair.schema_file(), default_branch_schema=base_schema
    )

    assert _operation_targets(candidate) == [
        OperationTarget(
            operation_type=SchemaOperationType.ELEMENT_PROPERTY,
            kind=DEVICE_KIND,
            element_name=LEGACY_CODE_ATTRIBUTE,
            property_name="parameters.regex",
        ),
        OperationTarget(
            operation_type=SchemaOperationType.ELEMENT_PROPERTY,
            kind=DEVICE_KIND,
            element_name=LEGACY_CODE_ATTRIBUTE,
            property_name="regex",
        ),
    ]
    assert [line.line for line in refusal_lines(candidate)] == [
        "attribute.parameters.regex.update on MatrixDevice.legacy_code failed. "
        "Cause: the change of 'parameters.regex' on the attribute 'legacy_code' of MatrixDevice."
    ]
