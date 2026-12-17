from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub.core.branch import Branch
from infrahub.core.diff.model.diff import SchemaConflict
from infrahub.core.merge.constraints import MergeConstraintValidationResult
from infrahub.core.merge.graph_merger import GraphMerger
from infrahub.core.merge.schema_gate import MergeSchemaGateResult
from infrahub.core.timestamp import Timestamp
from infrahub.core.validators.model import SchemaViolation
from infrahub.exceptions import (
    GRAPH_MERGE_FAILED_REASON,
    MergeConstraintsViolatedError,
    MergeFailedError,
    MergeSchemaChangesRefusedError,
    ValidationError,
)
from tests.adapters.lock import LockTimeline, RecordingLockRegistry
from tests.helpers.merge_application_doubles import APPLICATION_ID
from tests.unit.core.schema_change.replay.helpers import ATTRIBUTES, set_element_property

from .helpers import (
    CHECK_SCHEMA_CHANGES,
    MERGE_GRAPH,
    UPDATE_BRANCH_DIFF,
    FixedMergeSchemaGate,
    RecordingDiffCoordinator,
    RecordingDiffLocker,
    RecordingDiffMerger,
    SchemaGateCheck,
    build_merge_plan,
    step_ids_of,
)

if TYPE_CHECKING:
    from infrahub.core.schema.schema_branch import SchemaBranch

DEFAULT_BRANCH_NAME = "main"
BRANCH_NAME = "branch-1"
DEVICE = "TestingDevice"
USER_ID = "4d0c7e2a-6b19-4f3e-8a52-c1d9e7f30b64"
MERGE_AT = "2026-12-07T10:00:00.000000Z"
DIFF_LOCK = "diff-update.main__branch-1"
NODE_VALUE = "SN-48213"
LABEL_HEIGHT = set_element_property(
    kind=DEVICE, section=ATTRIBUTES, name="height", property_name="label", value="Rack units"
)
DUPLICATE_SERIAL = SchemaViolation(
    node_id="18a2cd60-1111-4a6b-9c3d-2e4f6a8b0c1d",
    node_kind=DEVICE,
    display_label="atlanta",
    full_display_label="atlanta",
    message="Node atlanta (TestingDevice: 18a2cd60-1111-4a6b-9c3d-2e4f6a8b0c1d) is not compliant.",
)


@dataclass(frozen=True)
class MergerHarness:
    """A graph merger built on doubles that share `order`, the names of their calls in the order they were made."""

    merger: GraphMerger
    order: list[str]
    timeline: LockTimeline
    diff_coordinator: RecordingDiffCoordinator
    schema_gate: FixedMergeSchemaGate
    diff_merger: RecordingDiffMerger
    gate_result: MergeSchemaGateResult
    source_branch: Branch
    destination_branch: Branch

    async def merge(self) -> MergeSchemaGateResult:
        return await self.merger.merge(at=Timestamp(MERGE_AT), user_id=USER_ID)


def build_harness(
    base_schema: SchemaBranch,
    *,
    result_stored: bool = True,
    gate_error: Exception | None = None,
    constraint_result: MergeConstraintValidationResult | None = None,
    graph_merge_error: Exception | None = None,
) -> MergerHarness:
    plan = build_merge_plan(base_schema=base_schema, branch_changes=[[LABEL_HEIGHT]])
    gate_result = MergeSchemaGateResult(
        result_stored=result_stored,
        plan=plan,
        application_id=APPLICATION_ID,
        step_ids=step_ids_of(plan),
        constraint_result=constraint_result or MergeConstraintValidationResult(),
    )
    order: list[str] = []
    timeline = LockTimeline()
    source_branch = Branch(name=BRANCH_NAME)
    destination_branch = Branch(name=DEFAULT_BRANCH_NAME)
    diff_coordinator = RecordingDiffCoordinator(order=order)
    schema_gate = FixedMergeSchemaGate(order=order, timeline=timeline, result=gate_result, error=gate_error)
    diff_merger = RecordingDiffMerger(order=order, timeline=timeline, error=graph_merge_error)
    return MergerHarness(
        merger=GraphMerger(
            source_branch=source_branch,
            destination_branch=destination_branch,
            diff_coordinator=diff_coordinator,
            diff_merger=diff_merger,
            diff_locker=RecordingDiffLocker(lock_registry=RecordingLockRegistry(timeline=timeline)),
            schema_gate=schema_gate,
        ),
        order=order,
        timeline=timeline,
        diff_coordinator=diff_coordinator,
        schema_gate=schema_gate,
        diff_merger=diff_merger,
        gate_result=gate_result,
        source_branch=source_branch,
        destination_branch=destination_branch,
    )


async def test_merge_checks_the_schema_changes_and_the_data_diff_then_merges_the_graph_under_the_diff_lock(
    equivalence_base_schema: SchemaBranch,
) -> None:
    harness = build_harness(equivalence_base_schema)

    result = await harness.merge()

    assert result is harness.gate_result
    assert harness.order == [UPDATE_BRANCH_DIFF, CHECK_SCHEMA_CHANGES, MERGE_GRAPH]
    assert harness.diff_coordinator.updates == [(harness.destination_branch, harness.source_branch)]
    assert harness.schema_gate.checks == [SchemaGateCheck(merge_at=Timestamp(MERGE_AT), user_id=USER_ID)]
    for checkpoint in (CHECK_SCHEMA_CHANGES, MERGE_GRAPH):
        harness.timeline.assert_held_at_checkpoint(lock_name=DIFF_LOCK, label=checkpoint)
    assert harness.timeline.currently_held() == set()


async def test_graph_merge_leaves_out_the_kinds_that_store_the_schema(equivalence_base_schema: SchemaBranch) -> None:
    harness = build_harness(equivalence_base_schema)

    await harness.merge()

    assert len(harness.diff_merger.graph_merges) == 1
    graph_merge = harness.diff_merger.graph_merges[0]
    assert (graph_merge.at, graph_merge.user_id) == (Timestamp(MERGE_AT), USER_ID)
    assert sorted(graph_merge.excluded_kinds) == [
        "SchemaAttribute",
        "SchemaGeneric",
        "SchemaNode",
        "SchemaRelationship",
    ]


async def test_refusal_of_the_schema_changes_is_raised_as_it_is(
    equivalence_base_schema: SchemaBranch,
) -> None:
    refusal = MergeSchemaChangesRefusedError("The branch changed a renamed field.")
    harness = build_harness(equivalence_base_schema, gate_error=refusal)

    with pytest.raises(MergeSchemaChangesRefusedError, match=r"^The branch changed a renamed field\.$") as exc_info:
        await harness.merge()

    assert exc_info.value is refusal
    assert harness.order == [UPDATE_BRANCH_DIFF, CHECK_SCHEMA_CHANGES]
    assert harness.timeline.currently_held() == set()


@pytest.mark.parametrize(
    ("result_stored", "advice"),
    [
        pytest.param(
            True, "See the pre-merge results on the source branch for details you have permission to view.", id="saved"
        ),
        pytest.param(False, "The details could not be saved. Run the pre-merge checks again.", id="write_failed"),
    ],
)
async def test_violation_of_the_data_diff_refuses_the_merge_before_the_graph_merge(
    equivalence_base_schema: SchemaBranch,
    result_stored: bool,
    advice: str,
) -> None:
    conflict = SchemaConflict(
        name="TestingDevice.serial",
        type="attribute.unique.update",
        kind=DEVICE,
        id=DUPLICATE_SERIAL.node_id,
        path="TestingDevice.serial",
        value=DUPLICATE_SERIAL.message,
        branch=BRANCH_NAME,
    )
    harness = build_harness(
        equivalence_base_schema,
        result_stored=result_stored,
        constraint_result=MergeConstraintValidationResult(violations=[DUPLICATE_SERIAL], schema_conflicts=[conflict]),
    )

    with pytest.raises(MergeConstraintsViolatedError) as exc_info:
        await harness.merge()

    assert exc_info.value.message == f"Cannot merge because data constraints failed. {advice}"
    assert exc_info.value.violations == [DUPLICATE_SERIAL]
    assert exc_info.value.schema_conflicts == [conflict]
    harness.timeline.assert_held_at_checkpoint(lock_name=DIFF_LOCK, label=CHECK_SCHEMA_CHANGES)
    assert harness.timeline.currently_held() == set()
    assert harness.order == [UPDATE_BRANCH_DIFF, CHECK_SCHEMA_CHANGES]
    assert harness.diff_merger.graph_merges == []


async def test_failed_graph_merge_raises_a_merge_failure_whose_text_leaves_out_the_cause(
    equivalence_base_schema: SchemaBranch,
) -> None:
    cause = ValueError(f"Unable to merge the value '{NODE_VALUE}'")
    harness = build_harness(equivalence_base_schema, graph_merge_error=cause)

    with pytest.raises(
        MergeFailedError,
        match=(
            r"^Failed to merge branch 'branch-1': the merge of the branch's data failed, and the task log of the "
            r"merge holds its error$"
        ),
    ) as exc_info:
        await harness.merge()

    assert exc_info.value.reason == GRAPH_MERGE_FAILED_REASON
    assert exc_info.value.__cause__ is cause
    assert harness.timeline.currently_held() == set()


async def test_merge_of_a_branch_into_itself_is_refused_before_the_diff_is_updated(
    equivalence_base_schema: SchemaBranch,
) -> None:
    harness = build_harness(equivalence_base_schema)
    merger = GraphMerger(
        source_branch=harness.destination_branch,
        destination_branch=harness.destination_branch,
        diff_coordinator=harness.diff_coordinator,
        diff_merger=harness.diff_merger,
        diff_locker=RecordingDiffLocker(lock_registry=RecordingLockRegistry(timeline=harness.timeline)),
        schema_gate=harness.schema_gate,
    )

    with pytest.raises(ValidationError, match=r"^Unable to merge the branch 'main' into itself$"):
        await merger.merge(at=Timestamp(MERGE_AT), user_id=USER_ID)

    assert harness.order == []
