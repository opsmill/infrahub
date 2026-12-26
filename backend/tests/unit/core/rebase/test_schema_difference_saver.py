from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, override

import pytest

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.context import BranchContext, InfrahubContext
from infrahub.core.branch import Branch
from infrahub.core.migrations.schema.node_scope import CreatedNodesScope
from infrahub.core.rebase.protocols import StoredSchemaStore
from infrahub.core.rebase.schema_difference_saver import SchemaDifferenceSaver
from infrahub.core.rebase.step_migrator import RebaseStepMigrator
from infrahub.core.rebase.stored_schema_updater import StoredSchemaUpdater
from infrahub.core.schema.attribute_parameters import NumberPoolParameters
from infrahub.core.schema.manager import SchemaManager
from infrahub.core.schema.migration_runner import MigrationExecutor, SchemaUpdateMigrationRunner
from infrahub.core.timestamp import Timestamp
from infrahub.workflows.catalogue import SCHEMA_APPLY_MIGRATION
from tests.adapters.migration_recorder import RecordingMigrationRecordCreator
from tests.adapters.workflow import ExecutionRecordingWorkflow
from tests.unit.core.schema_change.replay.helpers import (
    ATTRIBUTES,
    add_element,
    add_kind,
    plan_two_sides,
    remove_element,
    remove_kind,
    rename_element,
    set_element_property,
    set_kind_property,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from infrahub.core.migrations.schema.models import SchemaApplyMigrationData
    from infrahub.core.models import SchemaDiff
    from infrahub.core.schema import GenericSchema, NodeSchema
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.operations import SchemaOperation
    from infrahub.core.schema_change.replay.planner import PlannedStep

BRANCH_NAME = "branch-1"
DEVICE = "TestingDevice"
RACK = "TestingRack"
STEP_ID = "7f0c2d5e-93ab-4b1e-8c44-1f6a0b7d2e90"
USER_ID = "4d0c7e2a-6b19-4f3e-8a52-c1d9e7f30b64"
REBASE_AT = Timestamp("2026-12-07T10:00:00.000000Z")
STEP_AT = Timestamp("2026-12-07T10:00:02.000000Z")
BRANCH_ATTRIBUTE_ID = "0d9f6c1a-5e27-4a83-b0c4-7e1f2a3b4c5d"
BRANCH_POOL_ID = "b83e4f70-1c2d-4e5f-9a6b-8c7d0e1f2a3b"
ORDER_WEIGHT_ON_THE_BRANCH = 4000

ADD_ASSET_TAG = add_element(
    kind=DEVICE, section=ATTRIBUTES, definition={"name": "asset_tag", "kind": "Text", "optional": True}
)
ADD_TICKET = add_element(
    kind=DEVICE,
    section=ATTRIBUTES,
    definition={
        "name": "ticket",
        "kind": "NumberPool",
        "read_only": True,
        "parameters": {"start_range": 1, "end_range": 100},
    },
)
ADD_RACK = add_kind(
    kind=RACK,
    definition={"name": "Rack", "namespace": "Testing", "attributes": [{"name": "name", "kind": "Text"}]},
)
IDENTIFY_BY_MANUFACTURER = set_kind_property(
    kind=DEVICE, property_name="human_friendly_id", value=["manufacturer__value", "part_number__value"]
)
RENAME_MANUFACTURER = rename_element(kind=DEVICE, section=ATTRIBUTES, name="manufacturer", new_name="vendor")


def label_height(label: str) -> SchemaOperation:
    return set_element_property(kind=DEVICE, section=ATTRIBUTES, name="height", property_name="label", value=label)


@dataclass(frozen=True)
class SchemaSave:
    schema: SchemaBranch
    changes: dict[str, set[str]]
    branch: Branch
    at: Timestamp
    user_id: str


def describe_changes(diff: SchemaDiff) -> dict[str, set[str]]:
    """Return what a difference names, by kind: `+` marks an addition, `-` a removal, and a path a changed property."""
    changes = {kind: {"+"} for kind in diff.added} | {kind: {"-"} for kind in diff.removed}
    for kind, kind_diff in diff.changed.items():
        changes[kind] = {name for name in kind_diff.changed if name not in {"attributes", "relationships"}}
        for section in ("attributes", "relationships"):
            section_diff = kind_diff.changed.get(section)
            if section_diff is None:
                continue
            changes[kind] |= {f"+{section}.{name}" for name in section_diff.added}
            changes[kind] |= {f"-{section}.{name}" for name in section_diff.removed}
            changes[kind] |= {
                f"{section}.{name}.{property_name}"
                for name, element_diff in section_diff.changed.items()
                if element_diff is not None
                for property_name in element_diff.changed
            }
    return changes


class RecordingStoredSchemaStore(StoredSchemaStore):
    """Holds the stored schema of a branch in memory, and keeps each save."""

    def __init__(self, schema: SchemaBranch) -> None:
        self.schema = schema
        self.saves: list[SchemaSave] = []

    @override
    async def read(self, *, branch: Branch) -> SchemaBranch:
        return self.schema

    @override
    async def save(
        self, *, schema: SchemaBranch, diff: SchemaDiff, branch: Branch, at: Timestamp, user_id: str
    ) -> None:
        self.saves.append(
            SchemaSave(schema=schema, changes=describe_changes(diff), branch=branch, at=at, user_id=user_id)
        )
        self.schema = schema.duplicate()
        for kind in diff.removed:
            self.schema.delete(name=kind)


@dataclass
class SaverHarness:
    schema_store: RecordingStoredSchemaStore
    schema_manager: SchemaManager = field(default_factory=SchemaManager)
    workflow: ExecutionRecordingWorkflow = field(default_factory=ExecutionRecordingWorkflow)
    branch: Branch = field(default_factory=lambda: Branch(name=BRANCH_NAME))

    async def save(self, step: PlannedStep) -> None:
        saver = SchemaDifferenceSaver(
            schema_store=self.schema_store,
            schema_updater=StoredSchemaUpdater(),
            step_migrator=RebaseStepMigrator(
                migration_runner=SchemaUpdateMigrationRunner(
                    executor=MigrationExecutor.WORKFLOW,
                    record_store=RecordingMigrationRecordCreator(),
                    workflow=self.workflow,
                ),
                schema_manager=self.schema_manager,
            ),
        )
        await saver.save_and_migrate(
            step_id=STEP_ID,
            step=step,
            target_branch=self.branch,
            at=STEP_AT,
            node_scope=CreatedNodesScope(branches=["main"], created_from=REBASE_AT, created_to=STEP_AT),
            operation_ats=[REBASE_AT],
            context=InfrahubContext(
                branch=BranchContext(name=BRANCH_NAME),
                account=AccountSession(auth_type=AuthType.JWT, authenticated=True, account_id=USER_ID),
            ),
            user_id=USER_ID,
        )

    @property
    def migration_messages(self) -> list[SchemaApplyMigrationData]:
        return [call["parameters"]["message"] for call in self.workflow.get_execute_calls_for(SCHEMA_APPLY_MIGRATION)]


def stored_form(schema: SchemaBranch) -> SchemaBranch:
    """Return the schema as the database holds it, without the kinds and the fields that its processing adds."""
    stored = schema.duplicate(name=BRANCH_NAME)
    for kind in (*stored.profile_names, *stored.template_names):
        stored.delete(name=kind)
    for kind in stored.node_and_generic_names:
        node = stored.get_node_or_generic_schema(name=kind)
        node.attributes = node.local_attributes
        node.relationships = [
            item for item in node.local_relationships if item.name not in {"profiles", "object_template"}
        ]
        stored.set(name=kind, schema=node)
    return stored


def change_kind(schema: SchemaBranch, kind: str, change: Callable[[NodeSchema | GenericSchema], None]) -> None:
    node = schema.get_node_or_generic_schema(name=kind)
    change(node)
    schema.set(name=kind, schema=node)


def planned_schema(step: PlannedStep) -> SchemaBranch:
    assert step.last_schema is not None
    return step.last_schema


async def test_step_whose_values_are_stored_writes_no_schema_and_runs_the_migrations_of_the_plan(
    equivalence_base_schema: SchemaBranch,
) -> None:
    (step,) = plan_two_sides(
        base_schema=equivalence_base_schema, branch_changes=[[ADD_ASSET_TAG, ADD_TICKET]]
    ).branch_on_default
    stored = stored_form(planned_schema(step))

    def give_the_ids_of_the_branch(device: NodeSchema | GenericSchema) -> None:
        device.get_attribute(name="asset_tag").id = BRANCH_ATTRIBUTE_ID
        parameters = device.get_attribute(name="ticket").parameters
        assert isinstance(parameters, NumberPoolParameters)
        parameters.number_pool_id = BRANCH_POOL_ID

    change_kind(schema=stored, kind=DEVICE, change=give_the_ids_of_the_branch)
    harness = SaverHarness(schema_store=RecordingStoredSchemaStore(schema=stored))

    await harness.save(step)

    assert harness.schema_store.saves == []
    (message,) = harness.migration_messages
    assert step.candidate is not None
    assert message.at == STEP_AT
    assert message.branch is harness.branch
    assert message.migrations == step.candidate.validation.migrations
    assert [(item.migration_name, item.path.field_name) for item in message.migrations] == [
        ("node.attribute.add", "asset_tag"),
        ("node.attribute.add", "ticket"),
    ]
    registry_schema = harness.schema_manager.get_schema_branch(name=BRANCH_NAME)
    assert registry_schema.name == BRANCH_NAME
    assert registry_schema.get_hash() == step.candidate.schema.get_hash()
    assert registry_schema is not step.candidate.schema


async def test_step_that_a_later_step_replaces_writes_no_schema(equivalence_base_schema: SchemaBranch) -> None:
    steps = plan_two_sides(
        base_schema=equivalence_base_schema,
        branch_changes=[
            [label_height("Rack units"), ADD_ASSET_TAG],
            [label_height("Height in rack units"), remove_element(kind=DEVICE, section=ATTRIBUTES, name="asset_tag")],
            [ADD_ASSET_TAG],
        ],
    ).branch_on_default
    harness = SaverHarness(schema_store=RecordingStoredSchemaStore(schema=stored_form(planned_schema(steps[0]))))

    for step in steps:
        await harness.save(step)

    assert len(steps) == 3
    assert harness.schema_store.saves == []


async def test_step_writes_the_new_name_of_an_attribute_that_the_default_branch_renamed(
    equivalence_base_schema: SchemaBranch,
) -> None:
    label_step, identifier_step = plan_two_sides(
        base_schema=equivalence_base_schema,
        default_branch_changes=[[RENAME_MANUFACTURER]],
        branch_changes=[[label_height("Rack units")], [IDENTIFY_BY_MANUFACTURER]],
    ).branch_on_default
    stored = stored_form(planned_schema(identifier_step))

    def set_the_values_that_the_branch_stored(device: NodeSchema | GenericSchema) -> None:
        device.human_friendly_id = ["manufacturer__value", "part_number__value"]
        device.uniqueness_constraints = [["manufacturer__value", "part_number__value"]]

    change_kind(schema=stored, kind=DEVICE, change=set_the_values_that_the_branch_stored)
    harness = SaverHarness(schema_store=RecordingStoredSchemaStore(schema=stored))

    await harness.save(label_step)
    assert harness.schema_store.saves == []
    await harness.save(identifier_step)

    (save,) = harness.schema_store.saves
    assert save.changes == {DEVICE: {"human_friendly_id", "uniqueness_constraints"}}
    assert (save.branch, save.at, save.user_id) == (harness.branch, STEP_AT, USER_ID)
    device = save.schema.get_node(name=DEVICE)
    assert device.human_friendly_id == ["vendor__value", "part_number__value"]
    assert device.get_id() == stored.get_node(name=DEVICE).get_id()


async def test_step_writes_the_planned_value_of_an_operation_that_it_leaves_out(
    equivalence_base_schema: SchemaBranch,
) -> None:
    (step,) = plan_two_sides(
        base_schema=equivalence_base_schema,
        default_branch_changes=[[ADD_RACK]],
        branch_changes=[[ADD_RACK, label_height("Rack units")]],
    ).branch_on_default
    assert [left_out.operation for left_out in step.left_out] == [ADD_RACK]
    stored = stored_form(planned_schema(step))

    def set_the_value_that_the_branch_stored(rack: NodeSchema | GenericSchema) -> None:
        name = rack.get_attribute(name="name")
        assert name.order_weight != ORDER_WEIGHT_ON_THE_BRANCH
        name.order_weight = ORDER_WEIGHT_ON_THE_BRANCH

    change_kind(schema=stored, kind=RACK, change=set_the_value_that_the_branch_stored)
    harness = SaverHarness(schema_store=RecordingStoredSchemaStore(schema=stored))

    await harness.save(step)

    (save,) = harness.schema_store.saves
    assert save.changes == {RACK: {"attributes.name.order_weight"}}


@dataclass(frozen=True)
class MissingChangeCase:
    name: str
    operation: SchemaOperation
    expected: dict[str, set[str]]


MISSING_CHANGE_CASES = [
    MissingChangeCase(name="added_kind", operation=ADD_RACK, expected={RACK: {"+"}}),
    MissingChangeCase(name="added_attribute", operation=ADD_ASSET_TAG, expected={DEVICE: {"+attributes.asset_tag"}}),
    MissingChangeCase(
        name="removed_attribute",
        operation=remove_element(kind=DEVICE, section=ATTRIBUTES, name="weight"),
        expected={DEVICE: {"-attributes.weight"}},
    ),
    MissingChangeCase(
        name="renamed_attribute", operation=RENAME_MANUFACTURER, expected={DEVICE: {"attributes.vendor.name"}}
    ),
    MissingChangeCase(name="removed_kind", operation=remove_kind(kind="TestingTag"), expected={"TestingTag": {"-"}}),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in MISSING_CHANGE_CASES])
async def test_step_writes_only_its_change_when_the_stored_schema_does_not_hold_it(
    case: MissingChangeCase, equivalence_base_schema: SchemaBranch
) -> None:
    step, later_step = plan_two_sides(
        base_schema=equivalence_base_schema, branch_changes=[[case.operation], [label_height("Rack units")]]
    ).branch_on_default
    harness = SaverHarness(schema_store=RecordingStoredSchemaStore(schema=stored_form(equivalence_base_schema)))

    await harness.save(step)
    await harness.save(later_step)

    assert [save.changes for save in harness.schema_store.saves] == [
        case.expected,
        {DEVICE: {"attributes.height.label"}},
    ]


async def test_step_without_a_candidate_is_refused_before_the_stored_schema_is_read(
    equivalence_base_schema: SchemaBranch,
) -> None:
    (step,) = plan_two_sides(base_schema=equivalence_base_schema, branch_changes=[[ADD_ASSET_TAG]]).branch_on_default
    harness = SaverHarness(schema_store=RecordingStoredSchemaStore(schema=equivalence_base_schema))

    with pytest.raises(
        ValueError, match=r"^The step of the schema change schema_change_101 \(version 101\) has no candidate to save$"
    ):
        await harness.save(replace(step, candidate=None))

    assert harness.schema_store.saves == []
    assert harness.workflow.calls == []
