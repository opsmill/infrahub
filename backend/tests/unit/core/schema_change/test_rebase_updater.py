from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub.core.branch import Branch
from infrahub.core.schema_change.difference_builder import SchemaDifferenceOperationBuilder
from infrahub.core.schema_change.enums import SchemaOperationSection, SchemaOperationType
from infrahub.core.schema_change.operation_builder import SchemaOperationBuilder
from infrahub.core.schema_change.operations import SchemaOperation
from infrahub.core.schema_change.rebase_updater import RebaseSchemaChangeUpdater
from infrahub.core.schema_change.replay.name_lineage import SchemaNameLineageBuilder
from infrahub.core.schema_change.replay.name_mover import SchemaOperationNameMover
from infrahub.core.schema_change.repository import AppliedSchemaChangeRange, AppliedSchemaChangeVersion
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
    LIST_APPLIED_SCHEMA_CHANGES,
    MOVE_OPERATION_NAMES,
    REPLACE_WITH_UPGRADE_SCHEMA_CHANGE,
    UNREADABLE_STORE_ERROR,
    FailingDifferenceBuilder,
    FailingRebaseSchemaChangeStore,
    RecordingRebaseSchemaChangeStore,
    RecordingSchemaChangeRepository,
    RecordingStoredSchemaReader,
    SchemaChangeRepositoryCall,
    StoredSchemaRead,
    UnreadableRebaseSchemaChangeStore,
)
from tests.unit.core.schema_change.replay.helpers import (
    ATTRIBUTES,
    RELATIONSHIPS,
    rename_element,
    rename_kind,
    schema_after,
    set_element_property,
    side_schema_changes,
    stored_schema_change,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.replay.planner import StoredSchemaChange

MAIN = "main"
FEATURE = "feature"
RECORDS_GRAPH_VERSION = 85
PREVIOUS_BRANCHED_FROM = Timestamp("2026-03-02T10:15:00Z")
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

LIST_CALL = SchemaChangeRepositoryCall(
    method=LIST_APPLIED_SCHEMA_CHANGES,
    arguments={
        "ranges": [
            AppliedSchemaChangeRange(branch=MAIN, applied_after=PREVIOUS_BRANCHED_FROM, applied_at_or_before=REBASE_AT),
            AppliedSchemaChangeRange(branch=FEATURE),
        ]
    },
)


ANCESTOR_SCHEMA_READ = StoredSchemaRead(branch=MAIN, at=PREVIOUS_BRANCHED_FROM.to_string())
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
    difference_builder: SchemaDifferenceOperationBuilder | None = None,
) -> UpdaterSetup:
    """Build an updater whose schema reader returns `default_branch_schema` for the default branch and `stored_schema` for the other one, at any time."""
    versions = RecordingSchemaChangeRepository(
        highest_versions={FEATURE: AppliedSchemaChangeVersion(schema_change_id=FEATURE_SCHEMA_CHANGE_ID, version=9)},
        highest_versions_at={MAIN: AppliedSchemaChangeVersion(schema_change_id=MAIN_SCHEMA_CHANGE_ID, version=2)},
    )
    schema_reader = RecordingStoredSchemaReader(schema=stored_schema, schemas_by_branch={MAIN: default_branch_schema})
    updater = RebaseSchemaChangeUpdater(
        store=store,
        version_resolver=SchemaChangeVersionResolver(repository=versions, default_branch_name=MAIN),
        schema_reader=schema_reader,
        name_mover=SchemaOperationNameMover(),
        lineage_builder=SchemaNameLineageBuilder(),
        difference_builder=difference_builder
        or SchemaDifferenceOperationBuilder(operation_builder=SchemaOperationBuilder()),
        records_graph_version=RECORDS_GRAPH_VERSION,
    )
    return UpdaterSetup(updater=updater, store=store, versions=versions, schema_reader=schema_reader)


def _branch(*, graph_version: int | None) -> Branch:
    return Branch(name=FEATURE, branched_from=REBASE_AT.to_string(), graph_version=graph_version)


async def _update(setup: UpdaterSetup, *, graph_version: int | None) -> None:
    await setup.updater.update(
        branch=_branch(graph_version=graph_version),
        default_branch=Branch(name=MAIN),
        previous_branched_from=PREVIOUS_BRANCHED_FROM,
        rebase_at=REBASE_AT,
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


def _applied_on_both_branches(*, main_operations: Sequence[SchemaOperation]) -> dict[str, list[StoredSchemaChange]]:
    return {
        MAIN: [stored_schema_change(version=5, operations=main_operations)],
        FEATURE: [
            stored_schema_change(version=3, operations=[LABEL_OF_DESCRIPTION]),
            stored_schema_change(version=4, operations=[LABEL_OF_MANUFACTURER]),
        ],
    }


@pytest.mark.parametrize("graph_version", [pytest.param(84, id="version_before"), pytest.param(None, id="no_version")])
async def test_update_replaces_the_schema_changes_of_a_branch_whose_graph_version_is_lower(
    equivalence_base_schema: SchemaBranch, graph_version: int | None
) -> None:
    setup = _build_updater(
        store=RecordingRebaseSchemaChangeStore(applied=_applied_on_both_branches(main_operations=[RENAME_DESCRIPTION])),
        default_branch_schema=equivalence_base_schema, stored_schema=_renamed_then_retyped_schema(equivalence_base_schema),
    )

    await _update(setup, graph_version=graph_version)

    assert setup.store.calls == [_replace_call(operation_groups=[[RENAME_DESCRIPTION], [CHANGE_KIND_OF_DETAILS]])]
    assert setup.versions.calls == [
        SchemaChangeRepositoryCall(method=GET_HIGHEST_APPLIED_VERSION_AT, arguments={"branch": MAIN, "at": REBASE_AT})
    ]
    assert setup.schema_reader.reads == [DEFAULT_BRANCH_SCHEMA_AT_THE_REBASE_READ, REBASED_SCHEMA_READ]


async def test_update_replaces_the_schema_changes_with_none_when_the_rebased_schema_equals_the_schema_of_the_default_branch(
    equivalence_base_schema: SchemaBranch,
) -> None:
    setup = _build_updater(store=RecordingRebaseSchemaChangeStore(), default_branch_schema=equivalence_base_schema, stored_schema=equivalence_base_schema.duplicate())

    await _update(setup, graph_version=84)

    assert setup.store.calls == [_replace_call(operation_groups=[])]


@pytest.mark.parametrize(
    "graph_version", [pytest.param(85, id="version_of_the_records"), pytest.param(86, id="later_version")]
)
async def test_update_moves_the_names_of_the_stored_operations_of_any_other_branch(
    equivalence_base_schema: SchemaBranch, graph_version: int
) -> None:
    setup = _build_updater(
        store=RecordingRebaseSchemaChangeStore(applied=_applied_on_both_branches(main_operations=[RENAME_DESCRIPTION])),
        default_branch_schema=equivalence_base_schema, stored_schema=equivalence_base_schema,
    )

    await _update(setup, graph_version=graph_version)

    assert setup.store.calls == [
        LIST_CALL,
        SchemaChangeRepositoryCall(
            method=MOVE_OPERATION_NAMES,
            arguments={"branch": FEATURE, "operations_by_schema_change": {"schema-change-3": [LABEL_OF_DETAILS]}},
        ),
    ]
    assert setup.versions.calls == []
    assert setup.schema_reader.reads == [ANCESTOR_SCHEMA_READ]


@dataclass(frozen=True)
class BranchRenamedTooCase:
    name: str
    branch_schema_changes: list[list[SchemaOperation]]
    """The schema changes that the branch applied, one after the other, from version 3."""

    main_operations: list[SchemaOperation]
    expected_moved: dict[str, list[SchemaOperation]]
    """The operations of each schema change of the branch that the rebase rewrites, by the ID of the schema change."""


BRANCH_RENAMED_TOO_CASES: list[BranchRenamedTooCase] = [
    BranchRenamedTooCase(
        name="element_of_a_kind_that_the_branch_renamed",
        branch_schema_changes=[
            [rename_kind(kind=TestKind.TAG, namespace="Testing", name="Label")],
            [
                set_element_property(
                    kind="TestingLabel", section=ATTRIBUTES, name="description", property_name="label", value="Notes"
                )
            ],
        ],
        main_operations=[RENAME_DESCRIPTION],
        expected_moved={
            "schema-change-4": [
                set_element_property(
                    kind="TestingLabel", section=ATTRIBUTES, name="details", property_name="label", value="Notes"
                )
            ]
        },
    ),
    BranchRenamedTooCase(
        name="element_name_that_the_branch_gave_to_another_element",
        branch_schema_changes=[
            [rename_element(kind=TestKind.DEVICE, section=ATTRIBUTES, name="part_number", new_name="reference")],
            [rename_element(kind=TestKind.DEVICE, section=ATTRIBUTES, name="manufacturer", new_name="part_number")],
            [
                set_element_property(
                    kind=TestKind.DEVICE, section=ATTRIBUTES, name="part_number", property_name="label", value="Vendor"
                )
            ],
        ],
        main_operations=[rename_element(kind=TestKind.DEVICE, section=ATTRIBUTES, name="part_number", new_name="sku")],
        expected_moved={
            "schema-change-3": [
                rename_element(kind=TestKind.DEVICE, section=ATTRIBUTES, name="sku", new_name="reference")
            ]
        },
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in BRANCH_RENAMED_TOO_CASES])
async def test_update_finds_each_stored_operation_by_the_names_that_the_branch_gave_before_it(
    equivalence_base_schema: SchemaBranch, test_case: BranchRenamedTooCase
) -> None:
    setup = _build_updater(
        store=RecordingRebaseSchemaChangeStore(
            applied={
                MAIN: [stored_schema_change(version=9, operations=test_case.main_operations)],
                FEATURE: side_schema_changes(test_case.branch_schema_changes, first_version=3),
            }
        ),
        default_branch_schema=equivalence_base_schema, stored_schema=equivalence_base_schema,
    )

    await _update(setup, graph_version=RECORDS_GRAPH_VERSION)

    assert setup.store.calls == [
        LIST_CALL,
        SchemaChangeRepositoryCall(
            method=MOVE_OPERATION_NAMES,
            arguments={"branch": FEATURE, "operations_by_schema_change": test_case.expected_moved},
        ),
    ]


@dataclass(frozen=True)
class NothingToMoveCase:
    name: str
    applied: dict[str, list[StoredSchemaChange]]
    expected_reads: list[StoredSchemaRead]


NOTHING_TO_MOVE_CASES: list[NothingToMoveCase] = [
    NothingToMoveCase(
        name="default_branch_renamed_nothing",
        applied=_applied_on_both_branches(main_operations=[LABEL_OF_MANUFACTURER]),
        expected_reads=[],
    ),
    NothingToMoveCase(
        name="default_branch_applied_no_schema_change",
        applied={FEATURE: [stored_schema_change(version=3, operations=[LABEL_OF_DESCRIPTION])]},
        expected_reads=[],
    ),
    NothingToMoveCase(
        name="branch_holds_no_schema_change",
        applied={MAIN: [stored_schema_change(version=5, operations=[RENAME_DESCRIPTION])]},
        expected_reads=[],
    ),
    NothingToMoveCase(
        name="branch_names_nothing_that_the_default_branch_renamed",
        applied={
            MAIN: [stored_schema_change(version=5, operations=[RENAME_DESCRIPTION])],
            FEATURE: [stored_schema_change(version=3, operations=[LABEL_OF_MANUFACTURER])],
        },
        expected_reads=[ANCESTOR_SCHEMA_READ],
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in NOTHING_TO_MOVE_CASES])
async def test_update_writes_nothing_when_no_stored_operation_names_what_the_default_branch_renamed(
    equivalence_base_schema: SchemaBranch, test_case: NothingToMoveCase
) -> None:
    setup = _build_updater(
        store=RecordingRebaseSchemaChangeStore(applied=test_case.applied), default_branch_schema=equivalence_base_schema, stored_schema=equivalence_base_schema
    )

    await _update(setup, graph_version=RECORDS_GRAPH_VERSION)

    assert setup.store.calls == [LIST_CALL]
    assert setup.schema_reader.reads == test_case.expected_reads


async def test_update_raises_the_error_of_an_unreadable_record_as_a_rebase_error_chained_to_it(
    equivalence_base_schema: SchemaBranch,
) -> None:
    setup = _build_updater(store=UnreadableRebaseSchemaChangeStore(), default_branch_schema=equivalence_base_schema, stored_schema=equivalence_base_schema)

    with pytest.raises(
        RebaseSchemaChangeRecordsError,
        match=(
            r"^The schema change records of the branch feature could not be read during its rebase: "
            rf"{UNREADABLE_STORE_ERROR}$"
        ),
    ) as exc_info:
        await _update(setup, graph_version=RECORDS_GRAPH_VERSION)

    assert isinstance(exc_info.value.__cause__, ValueError)
    assert setup.store.calls == [LIST_CALL]


@pytest.mark.parametrize(
    ("graph_version", "failed_write"),
    [
        pytest.param(84, REPLACE_WITH_UPGRADE_SCHEMA_CHANGE, id="replacement"),
        pytest.param(85, MOVE_OPERATION_NAMES, id="name_update"),
    ],
)
async def test_update_raises_the_error_of_a_record_write_as_a_rebase_error_chained_to_it(
    equivalence_base_schema: SchemaBranch, graph_version: int, failed_write: str
) -> None:
    setup = _build_updater(
        store=FailingRebaseSchemaChangeStore(applied=_applied_on_both_branches(main_operations=[RENAME_DESCRIPTION])),
        default_branch_schema=equivalence_base_schema, stored_schema=_renamed_then_retyped_schema(equivalence_base_schema),
    )

    with pytest.raises(
        RebaseSchemaChangeRecordsError,
        match=(
            r"^The schema change records of the branch feature could not be written during its rebase: "
            rf"{FAILING_STORE_ERROR}$"
        ),
    ) as exc_info:
        await _update(setup, graph_version=graph_version)

    assert isinstance(exc_info.value.__cause__, DatabaseError)
    assert setup.store.calls[-1].method == failed_write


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
    difference_error: Exception | None = None
    """The error that the difference builder raises; `None` builds the difference from the schemas."""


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
    RefusedDifferenceCase(
        name="reused_attribute_name",
        schema_changes=[],
        expected_text=(
            "The branch freed the attribute name 'serial' of 'TestingDevice' and gave it to another attribute. "
            f"{REUSED_NAME_ADVICE}"
        ),
        expected_cause=SchemaNameReusedError,
        difference_error=SchemaNameReusedError(kind=TestKind.DEVICE, section=ATTRIBUTES, name="serial"),
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in REFUSED_DIFFERENCE_CASES])
async def test_update_raises_a_difference_that_cannot_be_built_as_a_rebase_error_before_any_write(
    equivalence_base_schema: SchemaBranch, test_case: RefusedDifferenceCase
) -> None:
    difference_builder = (
        FailingDifferenceBuilder(error=test_case.difference_error) if test_case.difference_error is not None else None
    )
    rebased_schema = schema_after(
        schema=equivalence_base_schema,
        schema_changes=side_schema_changes(test_case.schema_changes, first_version=1),
    )
    setup = _build_updater(
        store=RecordingRebaseSchemaChangeStore(), default_branch_schema=equivalence_base_schema, stored_schema=rebased_schema, difference_builder=difference_builder
    )

    with pytest.raises(
        RebaseSchemaChangeRecordsError,
        match=(
            r"^The schema changes of the branch feature could not be built from its schema during its rebase: "
            rf"{re.escape(test_case.expected_text)}$"
        ),
    ) as exc_info:
        await _update(setup, graph_version=84)

    assert isinstance(exc_info.value.__cause__, test_case.expected_cause)
    assert setup.store.calls == []
