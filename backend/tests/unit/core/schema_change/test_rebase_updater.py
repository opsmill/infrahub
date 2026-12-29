from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

import pytest
from neo4j.exceptions import TransientError
from structlog.testing import capture_logs

from infrahub.core.branch import Branch
from infrahub.core.schema_change.enums import SchemaOperationSection, SchemaOperationType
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
)
from tests.constants import TestKind
from tests.unit.core.schema_change.helpers import (
    FAILING_STORE_ERROR,
    GET_HIGHEST_APPLIED_VERSION_AT,
    GIVE_BUILT_SCHEMA_CHANGES_TO_BRANCH,
    REWRITE_APPLIED_SCHEMA_CHANGES,
    FailingRebaseSchemaChangeStore,
    RecordingRebaseSchemaChangeStore,
    RecordingSchemaChangeRepository,
    SchemaChangeRepositoryCall,
)
from tests.unit.core.schema_change.replay.helpers import (
    ATTRIBUTES,
    add_element,
    plan_schema_changes,
    remove_element,
    rename_element,
    set_element_property,
    side_schema_changes,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.replay.planner import PlannedStep

MAIN = "main"
FEATURE = "feature"
REBASE_AT = Timestamp("2026-03-09T08:30:00Z")
APPLICATION_ID = "3d0b8f6e-51c7-4a29-9e14-c86a7d2f0b35"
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


@dataclass
class UpdaterSetup:
    """An updater with the store and the reader of versions that it was built with."""

    updater: RebaseSchemaChangeUpdater
    store: RecordingRebaseSchemaChangeStore
    versions: RecordingSchemaChangeRepository


def _build_updater(*, store: RecordingRebaseSchemaChangeStore) -> UpdaterSetup:
    versions = RecordingSchemaChangeRepository(
        highest_versions={FEATURE: AppliedSchemaChangeVersion(schema_change_id=FEATURE_SCHEMA_CHANGE_ID, version=9)},
        highest_versions_at={MAIN: AppliedSchemaChangeVersion(schema_change_id=MAIN_SCHEMA_CHANGE_ID, version=2)},
    )
    updater = RebaseSchemaChangeUpdater(
        store=store,
        built_change_store=store,
        version_resolver=SchemaChangeVersionResolver(repository=versions, default_branch_name=MAIN),
    )
    return UpdaterSetup(updater=updater, store=store, versions=versions)


async def _update_from_steps(setup: UpdaterSetup, *, steps: Sequence[PlannedStep]) -> None:
    await setup.updater.update_from_steps(
        application_id=APPLICATION_ID,
        branch=Branch(name=FEATURE, branched_from=REBASE_AT.to_string()),
        steps=steps,
    )


def _give_call(*, schema_change_ids: Sequence[str]) -> SchemaChangeRepositoryCall:
    return SchemaChangeRepositoryCall(
        method=GIVE_BUILT_SCHEMA_CHANGES_TO_BRANCH,
        arguments={"application_id": APPLICATION_ID, "schema_change_ids": list(schema_change_ids), "branch": FEATURE},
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
    setup = _build_updater(store=RecordingRebaseSchemaChangeStore())

    await _update_from_steps(setup, steps=plan.branch_on_default)

    assert setup.store.calls == [_give_call(schema_change_ids=[]), _rewrite_call(schema_changes=test_case.expected)]
    assert setup.versions.calls == [LAST_VERSION_ON_MAIN_CALL]


async def test_update_from_steps_gives_the_branch_the_schema_changes_without_a_version_before_it_rewrites_them(
    equivalence_base_schema: SchemaBranch,
) -> None:
    """The rebase built the first two schema changes, and the default branch had already made the first one."""
    removal, rename, stored = side_schema_changes(
        [[REMOVE_PART_NUMBER], [RENAME_DESCRIPTION], [LABEL_OF_DETAILS]], first_version=3
    )
    plan = plan_schema_changes(
        base_schema=equivalence_base_schema,
        default_branch_changes=side_schema_changes([[REMOVE_PART_NUMBER]], first_version=1),
        branch_changes=[replace(removal, version=None), replace(rename, version=None), stored],
    )
    assert plan.refusals == []
    setup = _build_updater(store=RecordingRebaseSchemaChangeStore())

    await _update_from_steps(setup, steps=plan.branch_on_default)

    assert setup.store.calls == [
        _give_call(schema_change_ids=[removal.schema_change_id, rename.schema_change_id]),
        _rewrite_call(
            schema_changes=[
                _rebased(removal.schema_change_id, []),
                _rebased(rename.schema_change_id, [RENAME_DESCRIPTION]),
                _rebased(stored.schema_change_id, [LABEL_OF_DETAILS]),
            ]
        ),
    ]


async def test_update_from_steps_writes_nothing_for_a_branch_without_a_schema_change() -> None:
    setup = _build_updater(store=RecordingRebaseSchemaChangeStore())

    await _update_from_steps(setup, steps=[])

    assert setup.store.calls == []


@pytest.mark.parametrize("failed_write", [GIVE_BUILT_SCHEMA_CHANGES_TO_BRANCH, REWRITE_APPLIED_SCHEMA_CHANGES])
async def test_update_from_steps_raises_a_rebase_error_without_the_text_of_a_failed_record_write_and_logs_that_error(
    equivalence_base_schema: SchemaBranch, failed_write: str
) -> None:
    plan = plan_schema_changes(
        base_schema=equivalence_base_schema,
        default_branch_changes=[],
        branch_changes=side_schema_changes([[LABEL_OF_MANUFACTURER]], first_version=3),
    )
    setup = _build_updater(
        store=FailingRebaseSchemaChangeStore(
            failed_write=failed_write, error=DatabaseError(message=FAILING_STORE_ERROR)
        )
    )

    with (
        capture_logs() as logs,
        pytest.raises(
            RebaseSchemaChangeRecordsError,
            match=r"^The schema change records of the branch feature could not be written during its rebase\.$",
        ) as exc_info,
    ):
        await _update_from_steps(setup, steps=plan.branch_on_default)

    assert isinstance(exc_info.value.__cause__, DatabaseError)
    assert str(exc_info.value.__cause__) == FAILING_STORE_ERROR
    assert [(entry["event"], entry["branch"], entry["exc_info"], entry["log_level"]) for entry in logs] == [
        ("Could not write the schema change records of the branch during its rebase", FEATURE, True, "error")
    ]
    assert setup.store.calls[-1].method == failed_write


@pytest.mark.parametrize("failed_write", [GIVE_BUILT_SCHEMA_CHANGES_TO_BRANCH, REWRITE_APPLIED_SCHEMA_CHANGES])
async def test_update_from_steps_raises_an_error_that_a_new_transaction_can_clear_as_it_is(
    equivalence_base_schema: SchemaBranch, failed_write: str
) -> None:
    plan = plan_schema_changes(
        base_schema=equivalence_base_schema,
        default_branch_changes=[],
        branch_changes=side_schema_changes([[LABEL_OF_MANUFACTURER]], first_version=3),
    )
    deadlock = TransientError("The transaction waits for a lock that another transaction holds")
    setup = _build_updater(store=FailingRebaseSchemaChangeStore(failed_write=failed_write, error=deadlock))

    with pytest.raises(TransientError) as exc_info:
        await _update_from_steps(setup, steps=plan.branch_on_default)

    assert exc_info.value is deadlock
    assert setup.store.calls[-1].method == failed_write
