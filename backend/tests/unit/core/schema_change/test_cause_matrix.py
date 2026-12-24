from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

import pytest

from infrahub.core.constants import HashableModelState, SchemaOperationCause, SchemaPathType
from infrahub.core.constants.schema import SCHEMA_ELEMENT_NAME_PROPERTY
from infrahub.core.schema import GenericSchema, MainSchemaTypes, SchemaRoot, core_models, internal_schema
from infrahub.core.schema.attribute_parameters import TextAttributeParameters
from infrahub.core.schema.attribute_schema import TextAttributeSchema
from infrahub.core.schema.cleared_fields import SchemaFieldClearer, SchemaFieldClears, SchemaFieldClearsReader
from infrahub.core.schema.derivation import SchemaValueRef
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.schema_change.applier import SchemaChangeApplier
from infrahub.core.schema_change.candidate import SchemaCandidateBuilder
from infrahub.core.schema_change.candidate_comparer import SchemaCandidateComparer
from infrahub.core.schema_change.cause_linker import SchemaCauseLinker
from infrahub.core.schema_change.enums import SchemaOperationSection, SchemaOperationType
from infrahub.core.schema_change.factory import build_schema_candidate_builder
from infrahub.core.schema_change.operation_builder import SchemaOperationBuilder
from infrahub.core.schema_change.operations import SchemaOperation
from infrahub.core.schema_change.schema_elements import find_element, find_element_by_id
from infrahub.core.schema_change.validation_refusal import ValidationRefusalRenderer
from infrahub.core.validators.model import SchemaViolation
from infrahub.core.validators.models.validate_migration import SchemaValidatorPathResponseData
from tests.unit.core.schema_change.cause_matrix_cases import (
    ASSET_TAG_ATTRIBUTE,
    CAUSE_MATRIX_PAIRS,
    CODE_ATTRIBUTE,
    CODE_REGEX,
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
    CauseMatrixPair,
    MatrixContext,
    MatrixFile,
    add_attribute,
    add_generic_to_inherit_from,
    make_attribute_unique,
    remove_attribute,
    remove_attribute_named_by_path_properties,
    rename_attribute_named_by_path_properties,
)
from tests.unit.core.schema_change.helpers import (
    FixedDerivationsProcessor,
    ItemCauses,
    ItemType,
    RecordingSchemaProcessor,
    causes_by_item,
    derived,
    item_causes,
    stated,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from infrahub.core.models import SchemaDiff, SchemaItemCause, SchemaUpdateConstraintInfo
    from infrahub.core.path import SchemaPath
    from infrahub.core.schema_change.applier import SchemaProcessor
    from infrahub.core.schema_change.candidate import SchemaCandidate
    from tests.unit.core.schema_change.helpers import ProcessingRun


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


def _value_at(target_path: SchemaPath) -> SchemaValueRef:
    """Return the reference to the value at a target path, by the rule the cause linker applies.

    The record check compares the records with values built by this same rule, so a wrong rule does not fail it; only
    the test that every migration and validation has a cause guards the rule.
    """
    # A path of a kind can repeat the property in its field name, and a reference to a kind names no element.
    if target_path.path_type == SchemaPathType.NODE:
        return SchemaValueRef(
            kind=target_path.schema_kind, path_type=SchemaPathType.NODE, property_name=target_path.property_name
        )
    return SchemaValueRef(
        kind=target_path.schema_kind,
        path_type=target_path.path_type,
        element_name=target_path.field_name,
        property_name=target_path.property_name,
    )


@dataclass(frozen=True)
class _ValueChangedByProcessing:
    item: CandidateItem
    value: SchemaValueRef


def _values_changed_by_processing(
    *, processing_run: ProcessingRun, load_diff: SchemaDiff
) -> list[_ValueChangedByProcessing]:
    # The load gives no item for a kind that it adds, and a kind that it removes is absent both before and after processing.
    kinds_added_or_removed = {*load_diff.added, *load_diff.removed}
    unprocessed_schema = processing_run.unprocessed_schema
    diff = unprocessed_schema.diff(other=processing_run.processed_schema)
    validation = unprocessed_schema.validate_update(other=processing_run.processed_schema, diff=diff)
    items = [
        *(
            (ItemType.MIGRATION, migration.migration_name, migration.path, migration.target_path)
            for migration in validation.migrations
        ),
        *(
            (ItemType.VALIDATION, constraint.constraint_name, constraint.path, constraint.target_path)
            for constraint in validation.constraints
        ),
    ]
    return [
        _ValueChangedByProcessing(
            item=CandidateItem(item_type=item_type, name=name, schema_path=path.get_path()),
            value=_value_at(target_path=target_path),
        )
        for item_type, name, path, target_path in items
        if path.schema_kind not in kinds_added_or_removed
    ]


def find_items_changed_by_processing(*, processing_run: ProcessingRun, load_diff: SchemaDiff) -> list[CandidateItem]:
    """Return the migrations, then the validations, of the values that processing changed after the operations."""
    return [item.item for item in _values_changed_by_processing(processing_run=processing_run, load_diff=load_diff)]


def find_items_changed_by_processing_without_record(
    *, processing_run: ProcessingRun, load_diff: SchemaDiff
) -> list[CandidateItem]:
    """Return the items of the values that processing changed after the operations and that no record of the run derives.

    An item names no entry of a list, so a record of any entry of its property derives its value.
    """
    derived_values = {replace(derivation.derived, entry=None) for derivation in processing_run.derivations}
    return [
        item.item
        for item in _values_changed_by_processing(processing_run=processing_run, load_diff=load_diff)
        if item.value not in derived_values
    ]


def _kind_dumps(schema: SchemaBranch) -> dict[str, str]:
    # The dump of the content, not the hash a kind was stored under, so a kind changed in place is seen too.
    return {name: schema.get(name=name, duplicate=False).model_dump_json() for name in schema.all_names}


@dataclass(frozen=True)
class CauseMatrixBaseSchemas:
    schemas: dict[str, SchemaBranch]
    """The processed internal and core schema with the kinds of one context, with IDs, by context name."""

    kind_dumps: dict[str, dict[str, str]]
    """The JSON dump of each kind of each base schema when it was built, by context name."""

    caches: dict[str, dict[str, MainSchemaTypes]]
    """The cache of each base schema, which the candidates built from it share, by context name."""

    cached_after_processing: dict[str, dict[str, MainSchemaTypes]]
    """The schemas in the cache of each base schema when it was built, by hash, by context name."""


@pytest.fixture(scope="session")
def cause_matrix_base_schema_build() -> CauseMatrixBaseSchemas:
    """The base schemas of the contexts, built once for the session, with the dumps that show a change to them."""
    schemas: dict[str, SchemaBranch] = {}
    caches: dict[str, dict[str, MainSchemaTypes]] = {}
    for context in MATRIX_CONTEXTS:
        cache: dict[str, MainSchemaTypes] = {}
        schema = SchemaBranch(cache=cache, name="main")
        for schema_root in (SchemaRoot(**internal_schema), SchemaRoot(**core_models)):
            schema_root.generate_uuid()
            schema.load_schema(schema=schema_root)
        schema.load_schema(schema=context.base_schema_file())
        schema.process()
        schemas[context.name] = schema
        caches[context.name] = cache
    return CauseMatrixBaseSchemas(
        schemas=schemas,
        kind_dumps={name: _kind_dumps(schema=schema) for name, schema in schemas.items()},
        caches=caches,
        cached_after_processing={name: dict(cache) for name, cache in caches.items()},
    )


@pytest.fixture(scope="session")
def cause_matrix_base_schemas(cause_matrix_base_schema_build: CauseMatrixBaseSchemas) -> dict[str, SchemaBranch]:
    """The base schemas of the contexts by context name, shared by the session, so no test may change them."""
    return cause_matrix_base_schema_build.schemas


def _build_candidate_builder(processor: SchemaProcessor) -> SchemaCandidateBuilder:
    return SchemaCandidateBuilder(
        clearer=SchemaFieldClearer(),
        operation_builder=SchemaOperationBuilder(),
        applier=SchemaChangeApplier(processor=processor),
        comparer=SchemaCandidateComparer(),
        linker=SchemaCauseLinker(),
    )


@dataclass(frozen=True)
class MatrixRun:
    candidate: SchemaCandidate
    processing_runs: list[ProcessingRun]
    branch_schema: SchemaBranch
    """The schema that the candidate was built from, shared by the session."""

    stored_by_the_build: dict[str, MainSchemaTypes]
    """The schemas that the build added to the cache it shares with the base schema, by hash."""


def _build_matrix_run(base_build: CauseMatrixBaseSchemas, context: MatrixContext, schema_root: SchemaRoot) -> MatrixRun:
    base_schema = base_build.schemas[context.name]
    cache = base_build.caches[context.name]
    cached_before = set(cache)
    processor = RecordingSchemaProcessor()

    candidate = _build_candidate_builder(processor=processor).from_schema_root(
        branch_schema=base_schema,
        schema_root=schema_root,
        default_branch_schema=base_schema,
        clears=SchemaFieldClears(),
    )
    return MatrixRun(
        candidate=candidate,
        processing_runs=processor.processing_runs,
        branch_schema=base_schema,
        stored_by_the_build={schema_hash: cache[schema_hash] for schema_hash in cache.keys() - cached_before},
    )


@pytest.fixture(scope="module", params=[pytest.param(pair, id=pair.name) for pair in CAUSE_MATRIX_PAIRS])
def matrix_run(request: pytest.FixtureRequest, cause_matrix_base_schema_build: CauseMatrixBaseSchemas) -> MatrixRun:
    """The candidate of one pair of the matrix and its processing run, built once for every test of the pair.

    The build of a pair that changes the base schema of its context fails, so the change does not reach later pairs.

    Raises:
        TypeError: When the parameter is not a pair of the matrix.

    """
    pair = request.param
    if not isinstance(pair, CauseMatrixPair):
        raise TypeError(f"{pair!r} is not a pair of the matrix")

    run = _build_matrix_run(
        base_build=cause_matrix_base_schema_build, context=pair.context, schema_root=pair.schema_file()
    )
    assert _kind_dumps(schema=run.branch_schema) == cause_matrix_base_schema_build.kind_dumps[pair.context.name], (
        f"building the candidate changed the base schema of the context {pair.context.name}"
    )
    return run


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


def _kinds_changed_after_they_were_cached(cached: dict[str, MainSchemaTypes]) -> list[str]:
    """Return the kind of each cached schema whose content no longer gives the hash it is cached under."""
    return sorted(schema.kind for schema_hash, schema in cached.items() if schema.get_hash() != schema_hash)


@pytest.mark.parametrize(
    "matrix_context", [pytest.param(matrix_context, id=matrix_context.name) for matrix_context in MATRIX_CONTEXTS]
)
def test_processing_the_base_schema_of_a_context_changes_no_schema_after_storing_it(
    cause_matrix_base_schema_build: CauseMatrixBaseSchemas, matrix_context: MatrixContext
) -> None:
    """The schema diff skips a kind that both schemas store under the same hash, so it misses a kind changed in place."""
    assert len(cause_matrix_base_schema_build.cached_after_processing[matrix_context.name]) > 0
    assert (
        _kinds_changed_after_they_were_cached(
            cause_matrix_base_schema_build.cached_after_processing[matrix_context.name]
        )
        == []
    )


def test_building_the_candidate_of_a_schema_change_changes_no_schema_after_storing_it(matrix_run: MatrixRun) -> None:
    candidate_schema = matrix_run.candidate.schema
    base_hashes = {
        stored_hash for hashes in matrix_run.branch_schema.to_dict().values() for stored_hash in hashes.values()
    }
    # A kind under a hash of the base schema holds a schema of the base schema, which the checks of the base schema cover.
    kinds_stored_under_another_hash = sorted(
        kind
        for hashes in candidate_schema.to_dict().values()
        for kind, stored_hash in hashes.items()
        if stored_hash not in base_hashes and candidate_schema.get(name=kind, duplicate=False).get_hash() != stored_hash
    )

    assert len(matrix_run.stored_by_the_build) > 0
    assert kinds_stored_under_another_hash == []
    # A step that stores a copy of a schema it changed in place leaves the changed schema in the cache only.
    assert _kinds_changed_after_they_were_cached(matrix_run.stored_by_the_build) == []


FAILING_NODE_MESSAGE = "Node sw1 is not compliant."
ONE_CAUSE_PREFIX = "Cause: "
SEVERAL_CAUSES_PREFIX = "Causes: "
PHRASE_SEPARATOR = "; "
DERIVED_LABEL = " (derived by schema processing)"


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


@dataclass(frozen=True)
class OperationCause:
    operation: SchemaOperation
    cause: SchemaOperationCause
    kind: str
    """The kind that the operation acts on, by its name after the load."""

    element_name: str | None
    """The attribute or relationship that the operation acts on, by its name after the load."""


def cause_without_rename(operation: SchemaOperation, cause: SchemaOperationCause) -> OperationCause:
    """Return the cause of an operation on a kind and an element that the load does not rename."""
    return OperationCause(operation=operation, cause=cause, kind=operation.kind, element_name=operation.element_name)


def _phrase_names_the_operation(phrase: str, cause: OperationCause) -> bool:
    operation = cause.operation
    kinds = [cause.kind]
    quoted_names = [cause.element_name, operation.property_name]
    if operation.operation_type == SchemaOperationType.NODE_RENAME:
        kinds.append(operation.kind)
    elif (
        operation.operation_type == SchemaOperationType.ELEMENT_PROPERTY
        and operation.property_name == SCHEMA_ELEMENT_NAME_PROPERTY
    ):
        quoted_names = [operation.element_name, cause.element_name]
    # A whole word, because the kind of a template, a profile or a renamed kind holds the kind it comes from.
    if any(re.search(rf"\b{re.escape(kind)}\b", phrase) is None for kind in kinds):
        return False
    return all(f"'{name}'" in phrase for name in quoted_names if name)


def causes_text_names_each_cause(causes_text: str, causes: Sequence[OperationCause]) -> bool:
    """Return whether the causes of a refusal line hold one phrase for each cause, in order, that names its operation.

    A phrase names the kind and the element by their names after the load, and a rename names the name before too. A
    phrase carries the derived label when its cause is derived, and only then.
    """
    prefix = ONE_CAUSE_PREFIX if len(causes) == 1 else SEVERAL_CAUSES_PREFIX
    if not causes or not causes_text.startswith(prefix) or not causes_text.endswith("."):
        return False
    phrases = causes_text.removeprefix(prefix).removesuffix(".").split(PHRASE_SEPARATOR)
    if len(phrases) != len(causes):
        return False
    return all(
        phrase.endswith(DERIVED_LABEL) == (cause.cause == SchemaOperationCause.DERIVED)
        and _phrase_names_the_operation(phrase=phrase.removesuffix(DERIVED_LABEL), cause=cause)
        for phrase, cause in zip(phrases, causes, strict=True)
    )


class _NamesByID:
    """Names what an operation acts on as after the load, through the IDs of the two schemas, not the renames of the load."""

    def __init__(self, branch_schema: SchemaBranch, candidate_schema: SchemaBranch) -> None:
        self.branch_schema = branch_schema
        self.candidate_schema = candidate_schema
        self.kinds_after_by_id = {
            kind_id: name
            for name, kind_id in candidate_schema.get_all_kind_id_map(nodes_and_generics_only=True).items()
            if kind_id is not None
        }

    def cause(self, operation: SchemaOperation, cause: SchemaOperationCause) -> OperationCause:
        """Return the cause of the operation, which keeps the names of an added or removed kind or element."""
        kept = cause_without_rename(operation=operation, cause=cause)
        if operation.operation_type == SchemaOperationType.NODE_ADD or not self.branch_schema.has(name=operation.kind):
            return kept
        kind_before = self.branch_schema.get(name=operation.kind, duplicate=False)
        kind = self.kinds_after_by_id.get(kind_before.id) if kind_before.id is not None else None
        if kind is None:
            return kept
        if (
            operation.operation_type == SchemaOperationType.ELEMENT_ADD
            or operation.section is None
            or operation.element_name is None
        ):
            return replace(kept, kind=kind)
        element_before = find_element(node=kind_before, section=operation.section, name=operation.element_name)
        if element_before is None or element_before.id is None:
            return replace(kept, kind=kind)
        element_after = find_element_by_id(
            node=self.candidate_schema.get(name=kind, duplicate=False),
            section=operation.section,
            element_id=element_before.id,
        )
        if element_after is None:
            return replace(kept, kind=kind)
        return replace(kept, kind=kind, element_name=element_after.name)


def find_refusal_lines_without_their_operations(
    candidate: SchemaCandidate, branch_schema: SchemaBranch
) -> list[RefusalLine]:
    """Return the refusal lines of the validations of a candidate that do not name each operation that caused them."""
    names = _NamesByID(branch_schema=branch_schema, candidate_schema=candidate.schema)
    lines: list[RefusalLine] = []
    for constraint in candidate.validation.constraints:
        line = _refusal_line(candidate=candidate, constraint=constraint)
        causes = [
            names.cause(operation=candidate.operations[cause.operation_position], cause=cause.cause)
            for cause in sorted(constraint.causes, key=lambda cause: cause.operation_position)
        ]
        if not causes_text_names_each_cause(causes_text=line.causes_text, causes=causes):
            lines.append(line)
    return lines


def test_the_refusal_line_of_every_validation_of_a_schema_change_names_an_operation_of_the_load(
    matrix_run: MatrixRun,
) -> None:
    assert (
        find_refusal_lines_without_their_operations(
            candidate=matrix_run.candidate, branch_schema=matrix_run.branch_schema
        )
        == []
    )


LABEL_ATTRIBUTE = "label"
BAY_ATTRIBUTE = "bay"
MOUNTED_NAME = "Mounted"
MOUNTED_KIND = f"{MATRIX_NAMESPACE}{MOUNTED_NAME}"
DEVICE_LABEL = "Network device"

SERIAL_UNIQUE_SET = SchemaOperation(
    operation_type=SchemaOperationType.ELEMENT_PROPERTY,
    kind=DEVICE_KIND,
    section=SchemaOperationSection.ATTRIBUTES,
    element_name=SERIAL_ATTRIBUTE,
    property_name="unique",
    value=True,
    previous_value=False,
)
DEVICE_CONSTRAINTS_SET = SchemaOperation(
    operation_type=SchemaOperationType.NODE_PROPERTY,
    kind=DEVICE_KIND,
    property_name="uniqueness_constraints",
    value=[[f"{SERIAL_ATTRIBUTE}__value"]],
    previous_value=[[f"{NAME_ATTRIBUTE}__value"]],
)
DEVICE_LABEL_SET = SchemaOperation(
    operation_type=SchemaOperationType.NODE_PROPERTY,
    kind=DEVICE_KIND,
    property_name="label",
    value=DEVICE_LABEL,
    previous_value="Device",
)
BOX_KIND = f"{MATRIX_NAMESPACE}Box"
FUNCTION_ATTRIBUTE = "function"
DEVICE_RENAMED = SchemaOperation(
    operation_type=SchemaOperationType.NODE_RENAME,
    kind=DEVICE_KIND,
    value={"name": "Box", "namespace": MATRIX_NAMESPACE},
    previous_value={"name": "Device", "namespace": MATRIX_NAMESPACE},
)
ROLE_RENAMED = SchemaOperation(
    operation_type=SchemaOperationType.ELEMENT_PROPERTY,
    kind=DEVICE_KIND,
    section=SchemaOperationSection.ATTRIBUTES,
    element_name=ROLE_ATTRIBUTE,
    property_name="name",
    value=FUNCTION_ATTRIBUTE,
    previous_value=ROLE_ATTRIBUTE,
)
ROLE_OPTIONAL_SET = SchemaOperation(
    operation_type=SchemaOperationType.ELEMENT_PROPERTY,
    kind=DEVICE_KIND,
    section=SchemaOperationSection.ATTRIBUTES,
    element_name=ROLE_ATTRIBUTE,
    property_name="optional",
    value=False,
    previous_value=True,
)


@dataclass(frozen=True)
class CausesTextTestCase:
    name: str
    causes_text: str
    causes: list[OperationCause]
    expected: bool


CAUSES_TEXT_TEST_CASES: list[CausesTextTestCase] = [
    CausesTextTestCase(
        name="one_phrase_for_each_cause_in_order_with_the_derived_label",
        causes_text=(
            "Causes: the change of 'unique' on the attribute 'serial' of MatrixDevice; "
            "the change of 'uniqueness_constraints' on MatrixDevice (derived by schema processing)."
        ),
        causes=[
            cause_without_rename(operation=SERIAL_UNIQUE_SET, cause=SchemaOperationCause.STATED),
            cause_without_rename(operation=DEVICE_CONSTRAINTS_SET, cause=SchemaOperationCause.DERIVED),
        ],
        expected=True,
    ),
    CausesTextTestCase(
        name="kind_named_only_inside_a_longer_kind",
        causes_text="Cause: the change of 'label' on TemplateMatrixDevice.",
        causes=[cause_without_rename(operation=DEVICE_LABEL_SET, cause=SchemaOperationCause.STATED)],
        expected=False,
    ),
    CausesTextTestCase(
        name="each_operation_named_by_the_phrase_of_another_cause",
        causes_text=(
            "Causes: the change of 'label' on MatrixDevice; "
            "the change of 'unique' on the attribute 'serial' of MatrixDevice."
        ),
        causes=[
            cause_without_rename(operation=SERIAL_UNIQUE_SET, cause=SchemaOperationCause.STATED),
            cause_without_rename(operation=DEVICE_LABEL_SET, cause=SchemaOperationCause.STATED),
        ],
        expected=False,
    ),
    CausesTextTestCase(
        name="derived_cause_without_the_derived_label",
        causes_text="Cause: the change of 'unique' on the attribute 'serial' of MatrixDevice.",
        causes=[cause_without_rename(operation=SERIAL_UNIQUE_SET, cause=SchemaOperationCause.DERIVED)],
        expected=False,
    ),
    CausesTextTestCase(
        name="stated_cause_with_the_derived_label",
        causes_text=(
            "Cause: the change of 'unique' on the attribute 'serial' of MatrixDevice (derived by schema processing)."
        ),
        causes=[cause_without_rename(operation=SERIAL_UNIQUE_SET, cause=SchemaOperationCause.STATED)],
        expected=False,
    ),
    CausesTextTestCase(
        name="fewer_phrases_than_causes",
        causes_text="Causes: the change of 'unique' on the attribute 'serial' of MatrixDevice.",
        causes=[
            cause_without_rename(operation=SERIAL_UNIQUE_SET, cause=SchemaOperationCause.STATED),
            cause_without_rename(operation=DEVICE_LABEL_SET, cause=SchemaOperationCause.STATED),
        ],
        expected=False,
    ),
    CausesTextTestCase(
        name="one_cause_after_the_prefix_of_several",
        causes_text="Causes: the change of 'label' on MatrixDevice.",
        causes=[cause_without_rename(operation=DEVICE_LABEL_SET, cause=SchemaOperationCause.STATED)],
        expected=False,
    ),
    CausesTextTestCase(
        name="renamed_attribute_named_after_the_load",
        causes_text="Cause: the change of 'optional' on the attribute 'function' of MatrixDevice.",
        causes=[
            OperationCause(
                operation=ROLE_OPTIONAL_SET,
                cause=SchemaOperationCause.STATED,
                kind=DEVICE_KIND,
                element_name=FUNCTION_ATTRIBUTE,
            )
        ],
        expected=True,
    ),
    CausesTextTestCase(
        name="renamed_attribute_named_before_the_load",
        causes_text="Cause: the change of 'optional' on the attribute 'role' of MatrixDevice.",
        causes=[
            OperationCause(
                operation=ROLE_OPTIONAL_SET,
                cause=SchemaOperationCause.STATED,
                kind=DEVICE_KIND,
                element_name=FUNCTION_ATTRIBUTE,
            )
        ],
        expected=False,
    ),
    CausesTextTestCase(
        name="renamed_kind_named_before_the_load",
        causes_text="Cause: the change of 'label' on MatrixDevice.",
        causes=[
            OperationCause(
                operation=DEVICE_LABEL_SET, cause=SchemaOperationCause.STATED, kind=BOX_KIND, element_name=None
            )
        ],
        expected=False,
    ),
    CausesTextTestCase(
        name="kind_rename_with_the_kind_before_and_after",
        causes_text="Cause: the rename of MatrixDevice to MatrixBox.",
        causes=[
            OperationCause(
                operation=DEVICE_RENAMED, cause=SchemaOperationCause.STATED, kind=BOX_KIND, element_name=None
            )
        ],
        expected=True,
    ),
    CausesTextTestCase(
        name="kind_rename_without_the_kind_before",
        causes_text="Cause: the change of the name of MatrixBox.",
        causes=[
            OperationCause(
                operation=DEVICE_RENAMED, cause=SchemaOperationCause.STATED, kind=BOX_KIND, element_name=None
            )
        ],
        expected=False,
    ),
    CausesTextTestCase(
        name="attribute_rename_with_the_attribute_before_and_after",
        causes_text="Cause: the rename of the attribute 'role' of MatrixDevice to 'function'.",
        causes=[
            OperationCause(
                operation=ROLE_RENAMED,
                cause=SchemaOperationCause.STATED,
                kind=DEVICE_KIND,
                element_name=FUNCTION_ATTRIBUTE,
            )
        ],
        expected=True,
    ),
    CausesTextTestCase(
        name="attribute_rename_without_the_attribute_before",
        causes_text="Cause: the change of 'name' on the attribute 'function' of MatrixDevice.",
        causes=[
            OperationCause(
                operation=ROLE_RENAMED,
                cause=SchemaOperationCause.STATED,
                kind=DEVICE_KIND,
                element_name=FUNCTION_ATTRIBUTE,
            )
        ],
        expected=False,
    ),
    CausesTextTestCase(
        name="no_cause_recorded",
        causes_text="No cause is recorded for this validation.",
        causes=[],
        expected=False,
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(case, id=case.name) for case in CAUSES_TEXT_TEST_CASES])
def test_the_refusal_line_check_pairs_each_phrase_with_its_own_cause(test_case: CausesTextTestCase) -> None:
    assert (
        causes_text_names_each_cause(causes_text=test_case.causes_text, causes=test_case.causes) is test_case.expected
    )


def test_an_item_derived_by_processing_has_no_cause_in_a_candidate_built_with_no_record(
    cause_matrix_base_schemas: dict[str, SchemaBranch],
) -> None:
    base_schema = cause_matrix_base_schemas[NODE_CONTEXT.name]
    schema_file = MatrixFile(root=NODE_CONTEXT.schema_file(), context=NODE_CONTEXT)
    make_attribute_unique(schema_file)

    candidate = _build_candidate_builder(processor=FixedDerivationsProcessor(derivations=[])).from_schema_root(
        branch_schema=base_schema,
        schema_root=schema_file.root,
        default_branch_schema=base_schema,
        clears=SchemaFieldClears(),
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


@pytest.fixture(scope="module")
def serial_made_unique_run(cause_matrix_base_schema_build: CauseMatrixBaseSchemas) -> MatrixRun:
    """The candidate of a file that makes `serial` unique in the context of a node, and its processing run."""
    schema_file = MatrixFile(root=NODE_CONTEXT.schema_file(), context=NODE_CONTEXT)
    make_attribute_unique(schema_file)
    return _build_matrix_run(
        base_build=cause_matrix_base_schema_build, context=NODE_CONTEXT, schema_root=schema_file.root
    )


UNIQUENESS_CONSTRAINTS_ITEMS_OF_THE_DEVICE = [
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
    serial_made_unique_run: MatrixRun,
) -> None:
    [processing_run] = serial_made_unique_run.processing_runs

    assert (
        find_items_changed_by_processing(
            processing_run=processing_run, load_diff=serial_made_unique_run.candidate.validation.diff
        )
        == UNIQUENESS_CONSTRAINTS_ITEMS_OF_THE_DEVICE
    )


def test_the_record_check_reports_an_item_that_processing_changes_when_no_record_derives_its_value(
    serial_made_unique_run: MatrixRun,
) -> None:
    [processing_run] = serial_made_unique_run.processing_runs
    load_diff = serial_made_unique_run.candidate.validation.diff

    assert find_items_changed_by_processing_without_record(processing_run=processing_run, load_diff=load_diff) == []
    assert (
        find_items_changed_by_processing_without_record(
            processing_run=replace(processing_run, derivations=[]), load_diff=load_diff
        )
        == UNIQUENESS_CONSTRAINTS_ITEMS_OF_THE_DEVICE
    )


@dataclass(frozen=True)
class OperationTarget:
    operation_type: SchemaOperationType
    kind: str
    element_name: str | None = None
    property_name: str | None = None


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


def _add_asset_tag_named_in_uniqueness_constraints(schema_file: MatrixFile) -> None:
    add_attribute(schema_file)
    schema_file.subject.uniqueness_constraints = [[f"{ASSET_TAG_ATTRIBUTE}__value"]]


@dataclass(frozen=True)
class ExactCausesTestCase:
    name: str
    context: MatrixContext
    change: Callable[[MatrixFile], None]
    expected_operations: list[OperationTarget]
    expected_items: list[ItemCauses]


EXACT_CAUSES_TEST_CASES: list[ExactCausesTestCase] = [
    ExactCausesTestCase(
        name="unique_set_on_an_attribute",
        context=NODE_CONTEXT,
        change=make_attribute_unique,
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
                name="attribute.unique.update", schema_path="schema/MatrixDevice/serial/unique", causes=[stated(0)]
            ),
            *_migration_and_validation(
                name="node.uniqueness_constraints.update",
                schema_path="schema/MatrixDevice/uniqueness_constraints",
                causes=[derived(0)],
            ),
        ],
    ),
    ExactCausesTestCase(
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
                name="attribute.unique.update", schema_path="schema/MatrixDevice/serial/unique", causes=[derived(0)]
            ),
            *_migration_and_validation(
                name="node.uniqueness_constraints.update",
                schema_path="schema/MatrixDevice/uniqueness_constraints",
                causes=[derived(0)],
            ),
        ],
    ),
    ExactCausesTestCase(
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
                name="attribute.unique.update", schema_path="schema/MatrixDevice/name/unique", causes=[derived(0)]
            ),
            *_migration_and_validation(
                name="attribute.unique.update", schema_path="schema/MatrixDevice/role/unique", causes=[stated(1)]
            ),
            *_migration_and_validation(
                name="node.uniqueness_constraints.update",
                schema_path="schema/MatrixDevice/uniqueness_constraints",
                causes=[stated(0), derived(1)],
            ),
        ],
    ),
    ExactCausesTestCase(
        name="attribute_added_to_a_generic_that_a_node_inherits_from",
        context=GENERIC_CONTEXT,
        change=add_attribute,
        expected_operations=[
            OperationTarget(
                operation_type=SchemaOperationType.ELEMENT_ADD, kind=EQUIPMENT_KIND, element_name=ASSET_TAG_ATTRIBUTE
            )
        ],
        expected_items=[
            *_migration_and_validation(
                name="node.attribute.add", schema_path="schema/MatrixDevice/asset_tag", causes=[derived(0)]
            ),
            *_migration_and_validation(
                name="node.attribute.add", schema_path="schema/MatrixEquipment/asset_tag", causes=[stated(0)]
            ),
        ],
    ),
    ExactCausesTestCase(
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
                name="node.attribute.add", schema_path="schema/MatrixDevice/asset_tag", causes=[stated(0)]
            ),
            *_migration_and_validation(
                name="node.uniqueness_constraints.update",
                schema_path="schema/MatrixDevice/uniqueness_constraints",
                causes=[derived(0)],
            ),
        ],
    ),
    ExactCausesTestCase(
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
                name="node.attribute.add", schema_path="schema/MatrixDevice/bay", causes=[derived(0), derived(1)]
            ),
            *_migration_and_validation(
                name="node.inherit_from.update", schema_path="schema/MatrixDevice", causes=[stated(0)]
            ),
            ItemCauses(
                item_type=ItemType.VALIDATION,
                name="node.inherit_from.update",
                schema_path="schema/MatrixDevice/inherit_from",
                causes=[stated(0)],
            ),
        ],
    ),
    ExactCausesTestCase(
        name="existing_generic_adopted_by_a_node",
        context=NODE_CONTEXT,
        change=add_generic_to_inherit_from,
        expected_operations=[
            OperationTarget(
                operation_type=SchemaOperationType.NODE_PROPERTY, kind=DEVICE_KIND, property_name="inherit_from"
            )
        ],
        expected_items=[
            *_migration_and_validation(
                name="node.attribute.add", schema_path="schema/MatrixDevice/spare_note", causes=[derived(0)]
            ),
            *_migration_and_validation(
                name="node.inherit_from.update", schema_path="schema/MatrixDevice", causes=[stated(0)]
            ),
            ItemCauses(
                item_type=ItemType.VALIDATION,
                name="node.inherit_from.update",
                schema_path="schema/MatrixDevice/inherit_from",
                causes=[stated(0)],
            ),
        ],
    ),
    ExactCausesTestCase(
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
                name="node.attribute.add", schema_path="schema/MatrixDevice/asset_tag", causes=[stated(1)]
            ),
            *_migration_and_validation(
                name="node.uniqueness_constraints.update",
                schema_path="schema/MatrixDevice/uniqueness_constraints",
                causes=[stated(0)],
            ),
        ],
    ),
    ExactCausesTestCase(
        name="attribute_named_by_the_path_properties_renamed",
        context=NODE_CONTEXT,
        change=rename_attribute_named_by_path_properties,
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
                name="attribute.name.update", schema_path="schema/MatrixDevice/hostname/name", causes=[stated(1)]
            ),
            *_migration_and_validation(
                name="node.uniqueness_constraints.update",
                schema_path="schema/MatrixDevice/uniqueness_constraints",
                causes=[derived(1)],
            ),
        ],
    ),
    ExactCausesTestCase(
        name="attribute_named_by_the_path_properties_removed",
        context=NODE_CONTEXT,
        change=remove_attribute_named_by_path_properties,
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
                name="node.attribute.remove", schema_path="schema/MatrixDevice/name", causes=[stated(0)]
            ),
            *_migration_and_validation(
                name="node.uniqueness_constraints.update",
                schema_path="schema/MatrixDevice/uniqueness_constraints",
                causes=[derived(0)],
            ),
        ],
    ),
    ExactCausesTestCase(
        name="attribute_of_an_inherited_uniqueness_constraint_removed_from_the_generic",
        context=GENERIC_CONTEXT,
        change=remove_attribute,
        expected_operations=[
            OperationTarget(
                operation_type=SchemaOperationType.ELEMENT_REMOVE, kind=EQUIPMENT_KIND, element_name=ROLE_ATTRIBUTE
            ),
        ],
        expected_items=[
            *_migration_and_validation(
                name="attribute.unique.update", schema_path="schema/MatrixEquipment/serial/unique", causes=[derived(0)]
            ),
            *_migration_and_validation(
                name="node.attribute.remove", schema_path="schema/MatrixEquipment/role", causes=[stated(0)]
            ),
            *_migration_and_validation(
                name="node.uniqueness_constraints.update",
                schema_path="schema/MatrixDevice/uniqueness_constraints",
                causes=[derived(0)],
            ),
            *_migration_and_validation(
                name="node.uniqueness_constraints.update",
                schema_path="schema/MatrixEquipment/uniqueness_constraints",
                causes=[derived(0)],
            ),
        ],
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(case, id=case.name) for case in EXACT_CAUSES_TEST_CASES])
def test_each_item_of_a_schema_change_has_its_exact_causes(
    test_case: ExactCausesTestCase, cause_matrix_base_schemas: dict[str, SchemaBranch]
) -> None:
    base_schema = cause_matrix_base_schemas[test_case.context.name]
    schema_file = MatrixFile(root=test_case.context.schema_file(), context=test_case.context)
    test_case.change(schema_file)

    candidate = build_schema_candidate_builder().from_schema_root(
        branch_schema=base_schema,
        schema_root=schema_file.root,
        default_branch_schema=base_schema,
        clears=SchemaFieldClears(),
    )

    assert _operation_targets(candidate) == test_case.expected_operations
    items = item_causes(candidate.validation)
    assert len(items) == len(test_case.expected_items)
    assert causes_by_item(items) == causes_by_item(test_case.expected_items)


def test_a_value_cleared_with_null_is_the_stated_cause_of_its_validation(
    cause_matrix_base_schemas: dict[str, SchemaBranch],
) -> None:
    base_schema = cause_matrix_base_schemas[NODE_CONTEXT.name]
    schema_file = MatrixFile(root=NODE_CONTEXT.schema_file(), context=NODE_CONTEXT)
    code_parameters = schema_file.subject.get_attribute(name=CODE_ATTRIBUTE).parameters
    assert isinstance(code_parameters, TextAttributeParameters)
    code_parameters.regex = None
    payload = schema_file.root.model_dump(mode="json", exclude_none=True)
    payload_code = next(
        attribute
        for node in payload["nodes"]
        for attribute in node["attributes"]
        if f"{node['namespace']}{node['name']}" == DEVICE_KIND and attribute["name"] == CODE_ATTRIBUTE
    )
    payload_code["parameters"]["regex"] = None

    candidate = build_schema_candidate_builder().from_schema_root(
        branch_schema=base_schema,
        schema_root=schema_file.root,
        default_branch_schema=base_schema,
        clears=SchemaFieldClearsReader().read(payloads=[payload]),
    )

    assert _operation_targets(candidate) == [
        OperationTarget(
            operation_type=SchemaOperationType.ELEMENT_PROPERTY,
            kind=DEVICE_KIND,
            element_name=CODE_ATTRIBUTE,
            property_name="parameters.regex",
        ),
        OperationTarget(
            operation_type=SchemaOperationType.ELEMENT_PROPERTY,
            kind=DEVICE_KIND,
            element_name=CODE_ATTRIBUTE,
            property_name="regex",
        ),
    ]
    assert [(operation.value, operation.previous_value) for operation in candidate.operations] == [
        (None, CODE_REGEX),
        (None, CODE_REGEX),
    ]
    expected_items = [
        ItemCauses(
            item_type=ItemType.VALIDATION,
            name="attribute.parameters.regex.update",
            schema_path="schema/MatrixDevice/code/parameters.regex",
            causes=[stated(0)],
        )
    ]
    items = item_causes(candidate.validation)
    assert len(items) == len(expected_items)
    assert causes_by_item(items) == causes_by_item(expected_items)
    assert find_refusal_lines_without_their_operations(candidate=candidate, branch_schema=base_schema) == []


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
        branch_schema=branch_schema,
        schema_root=schema_file.root,
        default_branch_schema=branch_schema,
        clears=SchemaFieldClears(),
    )

    assert _operation_targets(candidate) == [
        OperationTarget(operation_type=SchemaOperationType.NODE_PROPERTY, kind=DEVICE_KIND, property_name="label")
    ]
    expected_items = _migration_and_validation(
        name="node.uniqueness_constraints.update",
        schema_path="schema/MatrixDevice/uniqueness_constraints",
        causes=[],
    )
    items = item_causes(candidate.validation)
    assert len(items) == len(expected_items)
    assert causes_by_item(items) == causes_by_item(expected_items)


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
        branch_schema=branch_schema,
        schema_root=schema_file.root,
        default_branch_schema=branch_schema,
        clears=SchemaFieldClears(),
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
    expected_items = [
        *_migration_and_validation(
            name="attribute.name.update", schema_path="schema/MatrixDevice/label/name", causes=[stated(2)]
        ),
        *_migration_and_validation(
            name="attribute.unique.update",
            schema_path="schema/MatrixDevice/legacy_code/unique",
            causes=[derived(0)],
        ),
        *_migration_and_validation(
            name="node.attribute.remove", schema_path="schema/MatrixDevice/serial", causes=[stated(0)]
        ),
        *_migration_and_validation(
            name="node.uniqueness_constraints.update",
            schema_path="schema/MatrixDevice/uniqueness_constraints",
            causes=[derived(0), derived(2)],
        ),
    ]
    items = item_causes(candidate.validation)
    assert len(items) == len(expected_items)
    assert causes_by_item(items) == causes_by_item(expected_items)


def test_the_refusal_line_of_a_regex_stated_outside_parameters_names_the_change_of_parameters_regex(
    cause_matrix_base_schemas: dict[str, SchemaBranch],
) -> None:
    base_schema = cause_matrix_base_schemas[NODE_CONTEXT.name]
    schema_file = MatrixFile(root=NODE_CONTEXT.schema_file(), context=NODE_CONTEXT)
    schema_file.subject.get_attribute(name=LEGACY_CODE_ATTRIBUTE).regex = r"^[A-Z0-9]+$"

    candidate = build_schema_candidate_builder().from_schema_root(
        branch_schema=base_schema,
        schema_root=schema_file.root,
        default_branch_schema=base_schema,
        clears=SchemaFieldClears(),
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
