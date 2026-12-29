from __future__ import annotations

from typing import TYPE_CHECKING, override

import pytest

from infrahub.core.branch import Branch
from infrahub.core.merge.schema_gate import MergeSchemaGateResult
from infrahub.core.rebase.final_check import RebaseFinalCheck
from infrahub.core.schema import SchemaRoot, internal_schema
from infrahub.core.schema.manager import SchemaManager
from infrahub.core.schema_change.candidate_comparer import SchemaCandidateComparer
from infrahub.core.schema_change.schema_processor import SavedSchemaProcessor
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import MergeFinalCheckFailedError, MergeSchemaStepFailedError
from tests.helpers.final_check_doubles import FinalCheckCall, RecordingFinalCheck
from tests.unit.core.merge.helpers import build_merge_plan, step_ids_of
from tests.unit.core.schema_change.helpers import (
    RecordingStoredSchemaReader,
    StoredSchemaRead,
    build_base_schema_root,
    build_core_generics_schema_root,
    build_processed_schema,
)
from tests.unit.core.schema_change.replay.helpers import (
    ATTRIBUTES,
    add_element,
    remove_kind,
    rename_element,
    set_element_property,
)

if TYPE_CHECKING:
    from infrahub.core.merge.schema_plan_builder import MergeSchemaPlan
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.protocols import StoredSchemaReader

BRANCH_NAME = "branch-1"
DEVICE = "TestingDevice"
TAG = "TestingTag"
VIRTUAL_INTERFACE = "TestingVirtualInterface"
APPLICATION_ID = "2b6f1d80-7c3e-4a95-9d14-6e0f8a7b5c21"
STORED_ATTRIBUTE_ID = "0d9f6c1a-5e27-4a83-b0c4-7e1f2a3b4c5d"
STEP_TIMESTAMPS = (Timestamp("2026-12-07T10:00:01.000000Z"), Timestamp("2026-12-07T10:00:02.000000Z"))
READ_ERROR = "TestingDevice.human_friendly_id: manufacturer__value is invalid on schema TestingDevice"

ADD_ASSET_TAG = add_element(
    kind=DEVICE, section=ATTRIBUTES, definition={"name": "asset_tag", "kind": "Text", "optional": True}
)
LABEL_HEIGHT = set_element_property(
    kind=DEVICE, section=ATTRIBUTES, name="height", property_name="label", value="Rack units"
)


class FailingStoredSchemaReader(RecordingStoredSchemaReader):
    """Keeps each read, then raises the error of a stored schema that is not valid."""

    @override
    async def load_schema(self, *, branch: Branch, at: Timestamp | None = None) -> SchemaBranch:
        await super().load_schema(branch=branch, at=at)
        raise ValueError(READ_ERROR)


def build_gate_result(plan: MergeSchemaPlan) -> MergeSchemaGateResult:
    return MergeSchemaGateResult(plan=plan, application_id=APPLICATION_ID, step_ids=step_ids_of(plan))


async def run_check(
    *, schema_reader: StoredSchemaReader, schema_manager: SchemaManager, plan: MergeSchemaPlan
) -> RecordingFinalCheck:
    """Run the check, and return the check of the data that it was built with."""
    data_check = RecordingFinalCheck()
    check = RebaseFinalCheck(
        schema_reader=schema_reader,
        schema_processor=SavedSchemaProcessor(),
        schema_comparer=SchemaCandidateComparer(),
        schema_manager=schema_manager,
        branch=Branch(name=BRANCH_NAME),
        data_check=data_check,
    )
    await check.check(
        application_id=APPLICATION_ID,
        gate_result=build_gate_result(plan),
        step_timestamps=STEP_TIMESTAMPS,
    )
    return data_check


@pytest.fixture(scope="module")
def plan(equivalence_base_schema: SchemaBranch) -> MergeSchemaPlan:
    """A plan with a schema change of each side, built once for the module, so no test may change it."""
    return build_merge_plan(
        base_schema=equivalence_base_schema, default_branch_changes=[[LABEL_HEIGHT]], branch_changes=[[ADD_ASSET_TAG]]
    )


def copy_of_planned_schema(plan: MergeSchemaPlan) -> SchemaBranch:
    assert plan.plan.final_schema is not None
    return plan.plan.final_schema.duplicate(name=BRANCH_NAME)


async def test_stored_schema_that_differs_from_the_plan_only_by_an_id_is_loaded_before_the_data_is_checked(
    plan: MergeSchemaPlan,
) -> None:
    stored = copy_of_planned_schema(plan)
    device = stored.get_node(name=DEVICE)
    device.get_attribute(name="asset_tag").id = STORED_ATTRIBUTE_ID
    stored.set(name=DEVICE, schema=device)
    schema_reader = RecordingStoredSchemaReader(schema=stored)
    schema_manager = SchemaManager()

    data_check = await run_check(schema_reader=schema_reader, schema_manager=schema_manager, plan=plan)

    assert schema_reader.reads == [StoredSchemaRead(branch=BRANCH_NAME, at=None)]
    assert schema_manager.get_schema_branch(name=BRANCH_NAME) is stored
    assert data_check.calls == [
        FinalCheckCall(
            application_id=APPLICATION_ID, gate_result=build_gate_result(plan), step_timestamps=STEP_TIMESTAMPS
        )
    ]


async def test_stored_schema_without_the_kinds_that_the_plan_removes_is_the_planned_schema(
    equivalence_base_schema: SchemaBranch,
) -> None:
    plan = build_merge_plan(
        base_schema=equivalence_base_schema,
        default_branch_changes=[[remove_kind(kind=TAG)]],
        branch_changes=[[remove_kind(kind=VIRTUAL_INTERFACE)]],
    )
    schema_root = build_base_schema_root()
    schema_root.nodes = [node for node in schema_root.nodes if node.kind not in {TAG, VIRTUAL_INTERFACE}]
    stored = build_processed_schema([SchemaRoot(**internal_schema), build_core_generics_schema_root(), schema_root])
    schema_manager = SchemaManager()

    await run_check(schema_reader=RecordingStoredSchemaReader(schema=stored), schema_manager=schema_manager, plan=plan)

    assert schema_manager.get_schema_branch(name=BRANCH_NAME) is stored


async def test_stored_schema_that_differs_from_the_plan_raises_an_error_that_names_each_kind(
    plan: MergeSchemaPlan,
) -> None:
    stored = copy_of_planned_schema(plan)
    device = stored.get_node(name=DEVICE)
    device.get_attribute(name="height").label = "Height"
    stored.set(name=DEVICE, schema=device)
    stored.delete(name=TAG)

    with pytest.raises(
        MergeFinalCheckFailedError,
        match=(
            r"^the final check failed\. The stored schema differs from the planned schema for: "
            r"'TestingDevice', 'TestingTag'\.$"
        ),
    ) as exc_info:
        await run_check(
            schema_reader=RecordingStoredSchemaReader(schema=stored), schema_manager=SchemaManager(), plan=plan
        )

    assert exc_info.value.differing_kinds == (DEVICE, TAG)
    assert exc_info.value.outcomes == ()
    assert exc_info.value.step_timestamps == STEP_TIMESTAMPS


async def test_failed_read_raises_an_error_without_its_text_and_leaves_the_registry_unchanged(
    plan: MergeSchemaPlan,
) -> None:
    schema_manager = SchemaManager()
    schema_before = copy_of_planned_schema(plan)
    schema_manager.set_schema_branch(name=BRANCH_NAME, schema=schema_before)

    with pytest.raises(MergeSchemaStepFailedError, match=r"^the final check failed$") as exc_info:
        await run_check(
            schema_reader=FailingStoredSchemaReader(schema=schema_before), schema_manager=schema_manager, plan=plan
        )

    assert exc_info.value.step_timestamps == STEP_TIMESTAMPS
    assert str(exc_info.value.__cause__) == READ_ERROR
    assert schema_manager.get_schema_branch(name=BRANCH_NAME) is schema_before


async def test_plan_with_a_refused_step_is_refused_before_the_read(equivalence_base_schema: SchemaBranch) -> None:
    refused_plan = build_merge_plan(
        base_schema=equivalence_base_schema,
        default_branch_changes=[[rename_element(kind=DEVICE, section=ATTRIBUTES, name="height", new_name="units")]],
        branch_changes=[[rename_element(kind=DEVICE, section=ATTRIBUTES, name="height", new_name="rack_units")]],
    )
    schema_reader = RecordingStoredSchemaReader(schema=equivalence_base_schema)

    with pytest.raises(ValueError, match=r"^The final check of a rebase needs a plan without a refused step$"):
        await run_check(schema_reader=schema_reader, schema_manager=SchemaManager(), plan=refused_plan)

    assert schema_reader.reads == []
