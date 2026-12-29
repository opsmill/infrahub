from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest
from neo4j.exceptions import TransientError
from structlog.testing import capture_logs

from infrahub.core.branch import Branch
from infrahub.core.schema_change.difference_builder import SchemaDifferenceOperationBuilder
from infrahub.core.schema_change.enums import SchemaOperationSection, SchemaOperationType
from infrahub.core.schema_change.operation_builder import SchemaOperationBuilder
from infrahub.core.schema_change.operations import SchemaOperation
from infrahub.core.schema_change.rebase_updater import RebaseSchemaChangeUpdater
from infrahub.core.schema_change.repository import (
    AppliedSchemaChangeVersion,
    RebasedSchemaChange,
)
from infrahub.core.schema_change.version_resolver import SchemaChangeVersionResolver
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import (
    DatabaseError,
    RebaseSchemaChangeRecordsError,
    SchemaAttributeRenameChainError,
    SchemaNameReusedError,
)
from tests.constants import TestKind
from tests.unit.core.schema_change.helpers import (
    DEVICE_SPARE_SFPS_RELATIONSHIP,
    FAILING_STORE_ERROR,
    GET_HIGHEST_APPLIED_VERSION_AT,
    REPLACE_WITH_UPGRADE_SCHEMA_CHANGE,
    REWRITE_APPLIED_SCHEMA_CHANGES,
    FailingRebaseSchemaChangeStore,
    RecordingRebaseSchemaChangeStore,
    RecordingSchemaChangeRepository,
    RecordingStoredSchemaReader,
    SchemaChangeRepositoryCall,
    StoredSchemaRead,
)
from tests.unit.core.schema_change.replay.helpers import (
    ATTRIBUTES,
    RELATIONSHIPS,
    add_element,
    plan_schema_changes,
    remove_element,
    rename_element,
    rename_kind,
    schema_after,
    set_element_property,
    side_schema_changes,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.replay.planner import PlannedStep

MAIN = "main"
FEATURE = "feature"
RECORDS_GRAPH_VERSION = 85
REBASE_AT = Timestamp("2026-03-09T08:30:00Z")
MAIN_SCHEMA_CHANGE_ID = "b6e1d9a3-0c4f-4e72-8a5d-2f7c9b1e3d60"
FEATURE_SCHEMA_CHANGE_ID = "e47a2c5b-9d1e-4f36-b8c0-6a3d1f5e7b92"

RENAME_DESCRIPTION = SchemaOperation(
    operation_type=SchemaOperationType.ELEMENT_PROPERTY,
    kind=TestKind.TAG,
    section=SchemaOperationSection.ATTRIBUTES,
    element_name="description",
    property_name="name",
    value="details",
    previous_value="description",
)
CHANGE_KIND_OF_DETAILS = SchemaOperation(
    operation_type=SchemaOperationType.ELEMENT_PROPERTY,
    kind=TestKind.TAG,
    section=SchemaOperationSection.ATTRIBUTES,
    element_name="details",
    property_name="kind",
    value="TextArea",
    previous_value="Text",
)
LABEL_OF_DESCRIPTION = set_element_property(
    kind=TestKind.TAG, section=ATTRIBUTES, name="description", property_name="label", value="Notes"
)
LABEL_OF_DETAILS = set_element_property(
    kind=TestKind.TAG, section=ATTRIBUTES, name="details", property_name="label", value="Notes"
)
LABEL_OF_MANUFACTURER = set_element_property(
    kind=TestKind.DEVICE, section=ATTRIBUTES, name="manufacturer", property_name="label", value="Vendor"
)

LAST_VERSION_ON_MAIN_CALL = SchemaChangeRepositoryCall(
    method=GET_HIGHEST_APPLIED_VERSION_AT, arguments={"branch": MAIN, "at": REBASE_AT}
)
REBASED_SCHEMA_READ = StoredSchemaRead(branch=FEATURE, at=None)
DEFAULT_BRANCH_SCHEMA_AT_THE_REBASE_READ = StoredSchemaRead(branch=MAIN, at=REBASE_AT.to_string())


@dataclass
class UpdaterSetup:
    """An updater with the store and the readers that it was built with."""

    updater: RebaseSchemaChangeUpdater
    store: RecordingRebaseSchemaChangeStore
    versions: RecordingSchemaChangeRepository
    schema_reader: RecordingStoredSchemaReader


def _build_updater(
    *,
    store: RecordingRebaseSchemaChangeStore,
    stored_schema: SchemaBranch,
    default_branch_schema: SchemaBranch,
) -> UpdaterSetup:
    """Build an updater whose schema reader returns `default_branch_schema` for the default branch, at any time.

    It returns `stored_schema` for any other branch, at any time.
    """
    versions = RecordingSchemaChangeRepository(
        highest_versions={FEATURE: AppliedSchemaChangeVersion(schema_change_id=FEATURE_SCHEMA_CHANGE_ID, version=9)},
        highest_versions_at={MAIN: AppliedSchemaChangeVersion(schema_change_id=MAIN_SCHEMA_CHANGE_ID, version=2)},
    )
    schema_reader = RecordingStoredSchemaReader(schema=stored_schema, schemas_by_branch={MAIN: default_branch_schema})
    updater = RebaseSchemaChangeUpdater(
        store=store,
        version_resolver=SchemaChangeVersionResolver(repository=versions, default_branch_name=MAIN),
        schema_reader=schema_reader,
        difference_builder=SchemaDifferenceOperationBuilder(operation_builder=SchemaOperationBuilder()),
        records_graph_version=RECORDS_GRAPH_VERSION,
    )
    return UpdaterSetup(updater=updater, store=store, versions=versions, schema_reader=schema_reader)


def _branch(*, graph_version: int | None) -> Branch:
    return Branch(name=FEATURE, branched_from=REBASE_AT.to_string(), graph_version=graph_version)


async def _update_from_steps(setup: UpdaterSetup, *, graph_version: int | None, steps: Sequence[PlannedStep]) -> None:
    await setup.updater.update_from_steps(
        branch=_branch(graph_version=graph_version),
        default_branch=Branch(name=MAIN),
        rebase_at=REBASE_AT,
        steps=steps,
    )


def _replace_call(*, operation_groups: Sequence[Sequence[SchemaOperation]]) -> SchemaChangeRepositoryCall:
    return SchemaChangeRepositoryCall(
        method=REPLACE_WITH_UPGRADE_SCHEMA_CHANGE,
        arguments={
            "branch": FEATURE,
            "operation_groups": [list(operations) for operations in operation_groups],
            "version": 3,
            "parent_id": MAIN_SCHEMA_CHANGE_ID,
            "at": REBASE_AT,
        },
    )


def _rebased(
    schema_change_id: str, operations: Sequence[SchemaOperation], *, positions: Sequence[int] | None = None
) -> RebasedSchemaChange:
    """Return what a rebase leaves of a schema change, which keeps every operation when no position is given."""
    return RebasedSchemaChange(
        schema_change_id=schema_change_id,
        operations=tuple(operations),
        operation_positions=tuple(positions if positions is not None else range(len(operations))),
    )


def _rewrite_call(*, schema_changes: Sequence[RebasedSchemaChange]) -> SchemaChangeRepositoryCall:
    return SchemaChangeRepositoryCall(
        method=REWRITE_APPLIED_SCHEMA_CHANGES,
        arguments={
            "branch": FEATURE,
            "schema_changes": list(schema_changes),
            "version": 3,
            "parent_id": MAIN_SCHEMA_CHANGE_ID,
        },
    )


def _renamed_then_retyped_schema(schema: SchemaBranch) -> SchemaBranch:
    return schema_after(
        schema=schema,
        schema_changes=side_schema_changes(
            [
                [rename_element(kind=TestKind.TAG, section=ATTRIBUTES, name="description", new_name="details")],
                [
                    set_element_property(
                        kind=TestKind.TAG, section=ATTRIBUTES, name="details", property_name="kind", value="TextArea"
                    )
                ],
            ],
            first_version=1,
        ),
    )


@pytest.mark.parametrize("graph_version", [pytest.param(84, id="version_before"), pytest.param(None, id="no_version")])
async def test_update_from_steps_replaces_the_schema_changes_of_a_branch_whose_graph_version_is_lower(
    equivalence_base_schema: SchemaBranch, graph_version: int | None
) -> None:
    plan = plan_schema_changes(
        base_schema=equivalence_base_schema,
        default_branch_changes=[],
        branch_changes=side_schema_changes([[LABEL_OF_MANUFACTURER]], first_version=3),
    )
    setup = _build_updater(
        store=RecordingRebaseSchemaChangeStore(),
        default_branch_schema=equivalence_base_schema,
        stored_schema=_renamed_then_retyped_schema(equivalence_base_schema),
    )

    await _update_from_steps(setup, graph_version=graph_version, steps=plan.branch_on_default)

    assert setup.store.calls == [_replace_call(operation_groups=[[RENAME_DESCRIPTION], [CHANGE_KIND_OF_DETAILS]])]
    assert setup.versions.calls == [LAST_VERSION_ON_MAIN_CALL]
    assert setup.schema_reader.reads == [DEFAULT_BRANCH_SCHEMA_AT_THE_REBASE_READ, REBASED_SCHEMA_READ]


async def test_update_from_steps_replaces_the_schema_changes_with_none_when_the_rebased_schema_equals_the_schema_of_the_default_branch(
    equivalence_base_schema: SchemaBranch,
) -> None:
    setup = _build_updater(
        store=RecordingRebaseSchemaChangeStore(),
        default_branch_schema=equivalence_base_schema,
        stored_schema=equivalence_base_schema.duplicate(),
    )

    await _update_from_steps(setup, graph_version=84, steps=[])

    assert setup.store.calls == [_replace_call(operation_groups=[])]


ADD_SERIAL = add_element(
    kind=TestKind.DEVICE, section=ATTRIBUTES, definition={"name": "serial", "kind": "Text", "optional": True}
)
ADD_ASSET_TAG = add_element(
    kind=TestKind.DEVICE, section=ATTRIBUTES, definition={"name": "asset_tag", "kind": "Text", "optional": True}
)
REMOVE_PART_NUMBER = remove_element(kind=TestKind.DEVICE, section=ATTRIBUTES, name="part_number")


@dataclass(frozen=True)
class PlannedUpdateCase:
    name: str
    main_schema_changes: list[list[SchemaOperation]]
    branch_schema_changes: list[list[SchemaOperation]]
    """The schema changes that the branch applied, one after the other, from version 3."""

    expected: list[RebasedSchemaChange]


PLANNED_UPDATE_CASES: list[PlannedUpdateCase] = [
    PlannedUpdateCase(
        name="operations_take_the_names_of_the_default_branch",
        main_schema_changes=[[RENAME_DESCRIPTION]],
        branch_schema_changes=[[LABEL_OF_DESCRIPTION], [LABEL_OF_MANUFACTURER]],
        expected=[
            _rebased("schema-change-3", [LABEL_OF_DETAILS]),
            _rebased("schema-change-4", [LABEL_OF_MANUFACTURER]),
        ],
    ),
    PlannedUpdateCase(
        name="operation_left_out_beside_one_that_is_kept",
        main_schema_changes=[[REMOVE_PART_NUMBER]],
        branch_schema_changes=[[REMOVE_PART_NUMBER, LABEL_OF_MANUFACTURER]],
        expected=[_rebased("schema-change-3", [LABEL_OF_MANUFACTURER], positions=[1])],
    ),
    PlannedUpdateCase(
        name="schema_change_with_every_operation_left_out",
        main_schema_changes=[[REMOVE_PART_NUMBER]],
        branch_schema_changes=[[REMOVE_PART_NUMBER], [LABEL_OF_MANUFACTURER]],
        expected=[_rebased("schema-change-3", []), _rebased("schema-change-4", [LABEL_OF_MANUFACTURER])],
    ),
    PlannedUpdateCase(
        name="addition_that_takes_the_name_of_a_later_rename_that_is_left_out",
        main_schema_changes=[[ADD_SERIAL]],
        branch_schema_changes=[
            [ADD_SERIAL],
            [rename_element(kind=TestKind.DEVICE, section=ATTRIBUTES, name="serial", new_name="asset_tag")],
        ],
        expected=[_rebased("schema-change-3", [ADD_ASSET_TAG]), _rebased("schema-change-4", [])],
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in PLANNED_UPDATE_CASES])
async def test_update_from_steps_leaves_each_schema_change_the_operations_of_its_step(
    equivalence_base_schema: SchemaBranch, test_case: PlannedUpdateCase
) -> None:
    plan = plan_schema_changes(
        base_schema=equivalence_base_schema,
        default_branch_changes=side_schema_changes(test_case.main_schema_changes, first_version=1),
        branch_changes=side_schema_changes(test_case.branch_schema_changes, first_version=3),
    )
    assert plan.refusals == []
    setup = _build_updater(
        store=RecordingRebaseSchemaChangeStore(),
        default_branch_schema=equivalence_base_schema,
        stored_schema=equivalence_base_schema,
    )

    await _update_from_steps(setup, graph_version=RECORDS_GRAPH_VERSION, steps=plan.branch_on_default)

    assert setup.store.calls == [_rewrite_call(schema_changes=test_case.expected)]
    assert setup.versions.calls == [LAST_VERSION_ON_MAIN_CALL]


@dataclass(frozen=True)
class FailedWriteCase:
    name: str
    graph_version: int
    failed_write: str


FAILED_WRITE_CASES: list[FailedWriteCase] = [
    FailedWriteCase(name="replacement", graph_version=84, failed_write=REPLACE_WITH_UPGRADE_SCHEMA_CHANGE),
    FailedWriteCase(name="rewrite", graph_version=85, failed_write=REWRITE_APPLIED_SCHEMA_CHANGES),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in FAILED_WRITE_CASES])
async def test_update_from_steps_raises_a_rebase_error_without_the_text_of_a_failed_record_write_and_logs_that_error(
    equivalence_base_schema: SchemaBranch, test_case: FailedWriteCase
) -> None:
    plan = plan_schema_changes(
        base_schema=equivalence_base_schema,
        default_branch_changes=[],
        branch_changes=side_schema_changes([[LABEL_OF_MANUFACTURER]], first_version=3),
    )
    setup = _build_updater(
        store=FailingRebaseSchemaChangeStore(error=DatabaseError(message=FAILING_STORE_ERROR)),
        default_branch_schema=equivalence_base_schema,
        stored_schema=_renamed_then_retyped_schema(equivalence_base_schema),
    )

    with (
        capture_logs() as logs,
        pytest.raises(
            RebaseSchemaChangeRecordsError,
            match=r"^The schema change records of the branch feature could not be written during its rebase\.$",
        ) as exc_info,
    ):
        await _update_from_steps(setup, graph_version=test_case.graph_version, steps=plan.branch_on_default)

    assert isinstance(exc_info.value.__cause__, DatabaseError)
    assert str(exc_info.value.__cause__) == FAILING_STORE_ERROR
    assert [(entry["event"], entry["branch"], entry["exc_info"], entry["log_level"]) for entry in logs] == [
        ("Could not write the schema change records of the branch during its rebase", FEATURE, True, "error")
    ]
    assert setup.store.calls[-1].method == test_case.failed_write


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in FAILED_WRITE_CASES])
async def test_update_from_steps_raises_an_error_that_a_new_transaction_can_clear_as_it_is(
    equivalence_base_schema: SchemaBranch, test_case: FailedWriteCase
) -> None:
    plan = plan_schema_changes(
        base_schema=equivalence_base_schema,
        default_branch_changes=[],
        branch_changes=side_schema_changes([[LABEL_OF_MANUFACTURER]], first_version=3),
    )
    deadlock = TransientError("The transaction waits for a lock that another transaction holds")
    setup = _build_updater(
        store=FailingRebaseSchemaChangeStore(error=deadlock),
        default_branch_schema=equivalence_base_schema,
        stored_schema=_renamed_then_retyped_schema(equivalence_base_schema),
    )

    with pytest.raises(TransientError) as exc_info:
        await _update_from_steps(setup, graph_version=test_case.graph_version, steps=plan.branch_on_default)

    assert exc_info.value is deadlock
    assert setup.store.calls[-1].method == test_case.failed_write


REUSED_NAME_ADVICE = (
    "Make the branch's changes again on a new branch, and make each change that reuses a name in a separate "
    "schema load."
)


@dataclass(frozen=True)
class RefusedDifferenceCase:
    name: str
    schema_changes: list[list[SchemaOperation]]
    """The schema changes that the branch applied, one after the other."""

    expected_text: str
    """The text of the refusal after its prefix that names the branch."""

    expected_cause: type[Exception]


REFUSED_DIFFERENCE_CASES: list[RefusedDifferenceCase] = [
    RefusedDifferenceCase(
        name="swap_of_two_attribute_names",
        schema_changes=[
            [rename_element(kind=TestKind.DEVICE, section=ATTRIBUTES, name="manufacturer", new_name="vendor")],
            [rename_element(kind=TestKind.DEVICE, section=ATTRIBUTES, name="part_number", new_name="manufacturer")],
            [rename_element(kind=TestKind.DEVICE, section=ATTRIBUTES, name="vendor", new_name="part_number")],
        ],
        expected_text=(
            "The branch renamed the attributes 'manufacturer', 'part_number' of 'TestingDevice' so that one of them "
            f"took the name that another one had. {REUSED_NAME_ADVICE}"
        ),
        expected_cause=SchemaAttributeRenameChainError,
    ),
    RefusedDifferenceCase(
        name="chain_of_two_attribute_renames",
        schema_changes=[
            [rename_element(kind=TestKind.DEVICE, section=ATTRIBUTES, name="part_number", new_name="reference")],
            [rename_element(kind=TestKind.DEVICE, section=ATTRIBUTES, name="manufacturer", new_name="part_number")],
        ],
        expected_text=(
            "The branch renamed the attributes 'manufacturer', 'part_number', 'reference' of 'TestingDevice' so that "
            f"one of them took the name that another one had. {REUSED_NAME_ADVICE}"
        ),
        expected_cause=SchemaAttributeRenameChainError,
    ),
    RefusedDifferenceCase(
        name="kind_renamed_to_the_name_of_a_renamed_kind",
        schema_changes=[
            [rename_kind(kind=TestKind.TAG, namespace="Testing", name="Label")],
            [
                rename_kind(kind=TestKind.SFP, namespace="Testing", name="Tag"),
                set_element_property(
                    kind=TestKind.DEVICE,
                    section=RELATIONSHIPS,
                    name=DEVICE_SPARE_SFPS_RELATIONSHIP,
                    property_name="peer",
                    value=TestKind.TAG,
                ),
                set_element_property(
                    kind=TestKind.PHYSICAL_INTERFACE,
                    section=RELATIONSHIPS,
                    name="sfp",
                    property_name="peer",
                    value=TestKind.TAG,
                ),
            ],
        ],
        expected_text=f"The branch freed the kind name 'TestingTag' and gave it to another kind. {REUSED_NAME_ADVICE}",
        expected_cause=SchemaNameReusedError,
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in REFUSED_DIFFERENCE_CASES])
async def test_update_from_steps_raises_a_difference_that_cannot_be_built_as_a_rebase_error_before_any_write(
    equivalence_base_schema: SchemaBranch, test_case: RefusedDifferenceCase
) -> None:
    rebased_schema = schema_after(
        schema=equivalence_base_schema,
        schema_changes=side_schema_changes(test_case.schema_changes, first_version=1),
    )
    setup = _build_updater(
        store=RecordingRebaseSchemaChangeStore(),
        default_branch_schema=equivalence_base_schema,
        stored_schema=rebased_schema,
    )

    with pytest.raises(
        RebaseSchemaChangeRecordsError,
        match=(
            r"^The schema changes of the branch feature could not be built from its schema during its rebase: "
            rf"{re.escape(test_case.expected_text)}$"
        ),
    ) as exc_info:
        await _update_from_steps(setup, graph_version=84, steps=[])

    assert isinstance(exc_info.value.__cause__, test_case.expected_cause)
    assert setup.store.calls == []
