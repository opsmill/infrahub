from __future__ import annotations

import logging
import re
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

import pytest
from structlog.testing import capture_logs

from infrahub.core.branch import Branch
from infrahub.core.constants import SchemaOperationCause, SchemaPathType
from infrahub.core.diff.model.path import NodeDiffFieldSummary
from infrahub.core.merge.schema_gate import MergeSchemaGate, MergeSchemaGateResult, build_refusal_text
from infrahub.core.models import SchemaItemCause
from infrahub.core.path import SchemaPath
from infrahub.core.schema_change.enums import SchemaChangeApplicationStatus, SchemaChangeValidationResult
from infrahub.core.schema_change.factory import build_planned_kind_renames
from infrahub.core.schema_change.kind_node_change_repository import KindNodeChanges
from infrahub.core.schema_change.replay.name_lineage import SchemaNameLineageBuilder
from infrahub.core.schema_change.replay.renamed_field_detector import RenamedFieldChangeDetector
from infrahub.core.schema_change.replay.renamed_kind_node_detector import RenamedKindNodeChangeDetector
from infrahub.core.schema_change.replay.validation_runner import ValidationOutcome
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import DatabaseError, MergeConflictsUnresolvedError, MergeSchemaChangesRefusedError
from tests.helpers.merge_application_doubles import (
    APPLICATION_ID,
    CLOSE_MERGE_APPLICATION,
    CREATE_MERGE_APPLICATION,
    DELETE_UNAPPLIED_MERGE_APPLICATIONS,
    RecordingMergeApplicationStore,
)
from tests.unit.core.schema_change.replay.helpers import (
    ATTRIBUTES,
    FakeBranchDiffReader,
    FakeRenamedKindNodeChangeReader,
    add_element,
    rename_element,
    rename_kind,
    set_element_property,
)

from .helpers import (
    ASSET_TAG_PATH,
    BUILD_PLAN,
    CHECK_DATA_CONFLICTS,
    DEVICE_UNIQUENESS_PATH,
    NODE_VALUE,
    READ_VALIDATION_OUTCOMES,
    SERIAL_OPTIONAL_PATH,
    SERIAL_UNIQUE_PATH,
    BeforeMergeCheckRequest,
    FixedBeforeMergeCheck,
    FixedMergeSchemaPlanSource,
    RecordingDataConflictGate,
    build_merge_plan,
    errored_outcome,
    failed_outcome,
    passed_outcome,
    planned_step,
    planned_steps,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from infrahub.core.merge.schema_plan_builder import MergeSchemaPlan
    from infrahub.core.schema.schema_branch import SchemaBranch

DEFAULT_BRANCH_NAME = "main"
BRANCH_NAME = "branch-1"
DEVICE = "TestingDevice"
TAG = "TestingTag"
USER_ID = "4d0c7e2a-6b19-4f3e-8a52-c1d9e7f30b64"
MERGE_AT = "2026-12-07T10:00:00.000000Z"
ATLANTA_ID = "18a2cd60-1111-4a6b-9c3d-2e4f6a8b0c1d"
BOSTON_ID = "18a2cd60-2222-4a6b-9c3d-2e4f6a8b0c1d"
BRANCH_SCHEMA_CHANGE_ID = "schema-change-101"

MAKE_PART_NUMBER_UNIQUE = set_element_property(
    kind=DEVICE, section=ATTRIBUTES, name="part_number", property_name="unique", value=True
)
LABEL_HEIGHT = set_element_property(
    kind=DEVICE, section=ATTRIBUTES, name="height", property_name="label", value="Rack units"
)
RENAME_MANUFACTURER_TO_VENDOR = rename_element(kind=DEVICE, section=ATTRIBUTES, name="manufacturer", new_name="vendor")
RENAME_MANUFACTURER_TO_MAKER = rename_element(kind=DEVICE, section=ATTRIBUTES, name="manufacturer", new_name="maker")
RENAME_TAG_TO_LABEL = rename_kind(kind=TAG, namespace="Testing", name="Label")
PART_NUMBER_UNIQUE_PATH = SchemaPath(
    path_type=SchemaPathType.ATTRIBUTE, schema_kind=DEVICE, field_name="part_number", property_name="unique"
)
PART_NUMBER_IS_UNIQUE = ValidationOutcome(
    constraint_name="attribute.unique.update",
    schema_path=PART_NUMBER_UNIQUE_PATH,
    result=SchemaChangeValidationResult.PASSED,
    error=None,
    failing_nodes_total=0,
    failing_node_ids=(),
    failing_node_details=(),
    causes=(),
)
PART_NUMBER_HAS_DUPLICATES = ValidationOutcome(
    constraint_name="attribute.unique.update",
    schema_path=PART_NUMBER_UNIQUE_PATH,
    result=SchemaChangeValidationResult.FAILED,
    error=None,
    failing_nodes_total=2,
    failing_node_ids=(ATLANTA_ID, BOSTON_ID),
    failing_node_details=("part_number='PN-1'", "part_number='PN-1'"),
    causes=(),
)
RENAMED_ON_BOTH_BRANCHES_REFUSAL = (
    "Schema change 'schema_change_1' (version 1): Both branches renamed the attribute 'manufacturer' of "
    "'TestingDevice': the branch to 'maker', the default branch to 'vendor'. Make the branch's changes again on a new "
    "branch without the rename.\n"
    "Schema change 'schema_change_101' (version 101): Both branches renamed the attribute 'manufacturer' of "
    "'TestingDevice': the branch to 'maker', the default branch to 'vendor'. Make the branch's changes again on a new "
    "branch without the rename."
)
RENAMED_FIELD_REFUSAL = (
    "The default branch renamed the attribute 'manufacturer' of 'TestingDevice' to 'vendor', and the branch changed its "
    "value on 1 node (18a2cd60-1111-4a6b-9c3d-2e4f6a8b0c1d). Rebase the branch, then set the value again under the "
    "name 'vendor'."
)
RENAMED_KIND_NODE_REFUSAL = (
    "The branch renamed the kind 'TestingTag' to 'TestingLabel', and the default branch deleted, added an attribute "
    "to or changed the peers of 1 node of that kind "
    "(18a2cd60-1111-4a6b-9c3d-2e4f6a8b0c1d). Make the branch's changes again on a new branch without the rename."
)
FAILED_VALIDATION_REFUSAL = (
    "Schema change 'schema_change_101' (version 101): The validation attribute.unique.update of the attribute "
    "'part_number' of 'TestingDevice' failed for 2 objects.\n"
    "Fix the objects that fail these validations, and merge again."
)
CONFLICT_REFUSAL = (
    "Unable to merge the branch 'branch-1', conflict resolution missing: "
    "data/18a2cd60-1111-4a6b-9c3d-2e4f6a8b0c1d/height/value"
)


@dataclass(frozen=True)
class GateHarness:
    """A gate built on doubles that share `order`, the names of their calls in the order they were made."""

    gate: MergeSchemaGate
    order: list[str]
    store: RecordingMergeApplicationStore
    plan_source: FixedMergeSchemaPlanSource
    diff_reader: FakeBranchDiffReader
    node_change_reader: FakeRenamedKindNodeChangeReader
    conflict_gate: RecordingDataConflictGate
    before_merge_check: FixedBeforeMergeCheck
    source_branch: Branch
    destination_branch: Branch

    async def check(self) -> MergeSchemaGateResult:
        return await self.gate.check(merge_at=Timestamp(MERGE_AT), user_id=USER_ID)


def build_harness(
    plan: MergeSchemaPlan,
    *,
    field_summaries: Sequence[NodeDiffFieldSummary] = (),
    default_branch_node_changes: Sequence[KindNodeChanges] = (),
    conflict_error: Exception | None = None,
    outcomes: Mapping[str, Sequence[ValidationOutcome]] | None = None,
) -> GateHarness:
    """Build a gate for the merge of a branch whose plan is `plan`.

    Args:
        field_summaries: The fields that the diff of the branch lists as changed.
        default_branch_node_changes: The nodes of each kind that the default branch changed after the branch was
            created.
        conflict_error: What the data conflict gate raises.
        outcomes: The outcomes of the validations of each schema change of the branch, by its ID.

    """
    order: list[str] = []
    store = RecordingMergeApplicationStore(order=order)
    plan_source = FixedMergeSchemaPlanSource(plan=plan, order=order)
    diff_reader = FakeBranchDiffReader(field_summaries=field_summaries)
    node_change_reader = FakeRenamedKindNodeChangeReader(default_branch_changes=default_branch_node_changes)
    conflict_gate = RecordingDataConflictGate(order=order, error=conflict_error)
    before_merge_check = FixedBeforeMergeCheck(order=order, outcomes=outcomes or {})
    source_branch = Branch(name=BRANCH_NAME)
    destination_branch = Branch(name=DEFAULT_BRANCH_NAME)
    return GateHarness(
        gate=MergeSchemaGate(
            plan_builder=plan_source,
            renamed_field_detector=RenamedFieldChangeDetector(
                diff_reader=diff_reader, lineage_builder=SchemaNameLineageBuilder()
            ),
            renamed_kind_detector=RenamedKindNodeChangeDetector(
                node_change_reader=node_change_reader, kind_renames=build_planned_kind_renames()
            ),
            conflict_gate=conflict_gate,
            before_merge_check=before_merge_check,
            records=store,
            source_branch=source_branch,
            destination_branch=destination_branch,
        ),
        order=order,
        store=store,
        plan_source=plan_source,
        diff_reader=diff_reader,
        node_change_reader=node_change_reader,
        conflict_gate=conflict_gate,
        before_merge_check=before_merge_check,
        source_branch=source_branch,
        destination_branch=destination_branch,
    )


def refused_by_the_plan(base_schema: SchemaBranch) -> GateHarness:
    """Build the gate of a merge whose two sides renamed one attribute to two names."""
    plan = build_merge_plan(
        base_schema=base_schema,
        default_branch_changes=[[RENAME_MANUFACTURER_TO_VENDOR]],
        branch_changes=[[RENAME_MANUFACTURER_TO_MAKER]],
    )
    return build_harness(plan)


def refused_by_a_renamed_field(base_schema: SchemaBranch) -> GateHarness:
    """Build the gate of a merge whose branch changed a value of an attribute that the default branch renamed."""
    plan = build_merge_plan(
        base_schema=base_schema,
        default_branch_changes=[[RENAME_MANUFACTURER_TO_VENDOR]],
        branch_changes=[[MAKE_PART_NUMBER_UNIQUE]],
    )
    return build_harness(
        plan, field_summaries=[NodeDiffFieldSummary(kind=DEVICE, attribute_node_uuids={"manufacturer": {ATLANTA_ID}})]
    )


def refused_by_a_changed_node_of_a_renamed_kind(base_schema: SchemaBranch) -> GateHarness:
    """Build the gate of a merge whose default branch changed a node of a kind that the branch renamed."""
    plan = build_merge_plan(base_schema=base_schema, branch_changes=[[RENAME_TAG_TO_LABEL]])
    return build_harness(plan, default_branch_node_changes=[KindNodeChanges(kind=TAG, node_ids=(ATLANTA_ID,), total=1)])


def refused_by_a_validation(base_schema: SchemaBranch) -> GateHarness:
    """Build the gate of a merge whose branch made unique an attribute that two nodes hold with the same value."""
    plan = build_merge_plan(
        base_schema=base_schema, default_branch_changes=[[LABEL_HEIGHT]], branch_changes=[[MAKE_PART_NUMBER_UNIQUE]]
    )
    return build_harness(plan, outcomes={BRANCH_SCHEMA_CHANGE_ID: [PART_NUMBER_HAS_DUPLICATES]})


def refused_application_calls(harness: GateHarness, *, error: str) -> list[tuple[str, dict[str, object]]]:
    """Return the two writes that store the application of a refused merge with its steps and its error."""
    return [
        (
            CREATE_MERGE_APPLICATION,
            {
                "branch": DEFAULT_BRANCH_NAME,
                "source_branch": BRANCH_NAME,
                "at": Timestamp(MERGE_AT),
                "steps": planned_steps(harness.plan_source.plan),
                "user_id": USER_ID,
            },
        ),
        (
            CLOSE_MERGE_APPLICATION,
            {
                "application_id": APPLICATION_ID,
                "status": SchemaChangeApplicationStatus.REFUSED,
                "error": error,
                "user_id": USER_ID,
            },
        ),
    ]


def writes_after_the_deletion(harness: GateHarness) -> list[tuple[str, dict[str, object]]]:
    (deletion, *writes) = harness.store.calls
    assert deletion.method == DELETE_UNAPPLIED_MERGE_APPLICATIONS
    return [(call.method, call.arguments) for call in writes]


async def test_check_deletes_the_application_of_the_previous_merge_that_is_not_applied_before_it_reads_the_plan(
    equivalence_base_schema: SchemaBranch,
) -> None:
    plan = build_merge_plan(base_schema=equivalence_base_schema, branch_changes=[[MAKE_PART_NUMBER_UNIQUE]])
    harness = build_harness(plan, outcomes={BRANCH_SCHEMA_CHANGE_ID: [PART_NUMBER_IS_UNIQUE]})

    await harness.check()

    assert harness.order[:2] == [DELETE_UNAPPLIED_MERGE_APPLICATIONS, BUILD_PLAN]
    assert harness.store.calls_of(DELETE_UNAPPLIED_MERGE_APPLICATIONS) == [
        {"source_branch": BRANCH_NAME, "batch_size": 500}
    ]
    assert harness.plan_source.requests == [(harness.source_branch, harness.destination_branch)]


async def test_check_of_a_plan_without_a_step_stores_nothing_and_returns_no_application(
    equivalence_base_schema: SchemaBranch,
) -> None:
    plan = build_merge_plan(base_schema=equivalence_base_schema)
    harness = build_harness(plan)

    result = await harness.check()

    assert result == MergeSchemaGateResult(plan=plan, application_id=None, step_ids=())
    assert harness.order == [DELETE_UNAPPLIED_MERGE_APPLICATIONS, BUILD_PLAN, CHECK_DATA_CONFLICTS]
    assert harness.conflict_gate.checked == [harness.source_branch]
    assert harness.before_merge_check.requests == []


async def test_check_stores_a_refused_application_and_raises_for_a_step_that_the_plan_refuses(
    equivalence_base_schema: SchemaBranch,
) -> None:
    harness = refused_by_the_plan(equivalence_base_schema)

    with pytest.raises(MergeSchemaChangesRefusedError, match=rf"^{re.escape(RENAMED_ON_BOTH_BRANCHES_REFUSAL)}$"):
        await harness.check()

    assert writes_after_the_deletion(harness) == refused_application_calls(
        harness, error=RENAMED_ON_BOTH_BRANCHES_REFUSAL
    )
    assert harness.diff_reader.field_summary_requests == []
    assert harness.conflict_gate.checked == []
    assert harness.before_merge_check.requests == []


async def test_check_stores_a_refused_application_and_raises_for_a_value_changed_on_a_renamed_field(
    equivalence_base_schema: SchemaBranch,
) -> None:
    harness = refused_by_a_renamed_field(equivalence_base_schema)

    with pytest.raises(MergeSchemaChangesRefusedError, match=rf"^{re.escape(RENAMED_FIELD_REFUSAL)}$"):
        await harness.check()

    assert writes_after_the_deletion(harness) == refused_application_calls(harness, error=RENAMED_FIELD_REFUSAL)
    assert harness.conflict_gate.checked == []
    assert harness.before_merge_check.requests == []


async def test_check_stores_a_refused_application_and_raises_for_a_changed_node_of_a_renamed_kind(
    equivalence_base_schema: SchemaBranch,
) -> None:
    harness = refused_by_a_changed_node_of_a_renamed_kind(equivalence_base_schema)

    with pytest.raises(MergeSchemaChangesRefusedError, match=rf"^{re.escape(RENAMED_KIND_NODE_REFUSAL)}$"):
        await harness.check()

    assert writes_after_the_deletion(harness) == refused_application_calls(harness, error=RENAMED_KIND_NODE_REFUSAL)
    assert len(harness.node_change_reader.requests) == 1
    assert harness.conflict_gate.checked == []
    assert harness.before_merge_check.requests == []


async def test_refusal_of_the_conflict_gate_runs_no_validation_and_stores_no_application(
    equivalence_base_schema: SchemaBranch,
) -> None:
    plan = build_merge_plan(base_schema=equivalence_base_schema, branch_changes=[[MAKE_PART_NUMBER_UNIQUE]])
    conflict_error = MergeConflictsUnresolvedError(
        conflict_paths=[f"data/{ATLANTA_ID}/height/value"], branch_name=BRANCH_NAME
    )
    harness = build_harness(
        plan, conflict_error=conflict_error, outcomes={BRANCH_SCHEMA_CHANGE_ID: [PART_NUMBER_HAS_DUPLICATES]}
    )

    with pytest.raises(MergeConflictsUnresolvedError, match=rf"^{re.escape(CONFLICT_REFUSAL)}$") as exc_info:
        await harness.check()

    assert exc_info.value is conflict_error
    assert harness.order == [DELETE_UNAPPLIED_MERGE_APPLICATIONS, BUILD_PLAN, CHECK_DATA_CONFLICTS]
    assert harness.before_merge_check.requests == []


async def test_check_stores_a_refused_application_and_raises_for_a_validation_that_failed(
    equivalence_base_schema: SchemaBranch,
) -> None:
    harness = refused_by_a_validation(equivalence_base_schema)

    with pytest.raises(MergeSchemaChangesRefusedError, match=rf"^{re.escape(FAILED_VALIDATION_REFUSAL)}$"):
        await harness.check()

    assert writes_after_the_deletion(harness) == refused_application_calls(harness, error=FAILED_VALIDATION_REFUSAL)
    assert harness.order == [
        DELETE_UNAPPLIED_MERGE_APPLICATIONS,
        BUILD_PLAN,
        CHECK_DATA_CONFLICTS,
        READ_VALIDATION_OUTCOMES,
        CREATE_MERGE_APPLICATION,
        CLOSE_MERGE_APPLICATION,
    ]


async def test_check_creates_the_application_and_returns_the_ids_of_its_steps_when_every_validation_passes(
    equivalence_base_schema: SchemaBranch,
) -> None:
    plan = build_merge_plan(
        base_schema=equivalence_base_schema,
        default_branch_changes=[[RENAME_MANUFACTURER_TO_VENDOR]],
        branch_changes=[[MAKE_PART_NUMBER_UNIQUE], [LABEL_HEIGHT]],
    )
    harness = build_harness(
        plan,
        field_summaries=[NodeDiffFieldSummary(kind=DEVICE, attribute_node_uuids={"height": {ATLANTA_ID}})],
        outcomes={BRANCH_SCHEMA_CHANGE_ID: [PART_NUMBER_IS_UNIQUE], "schema-change-102": []},
    )

    result = await harness.check()

    assert result == MergeSchemaGateResult(
        plan=plan, application_id=APPLICATION_ID, step_ids=("step-0", "step-1", "step-2")
    )
    assert harness.order == [
        DELETE_UNAPPLIED_MERGE_APPLICATIONS,
        BUILD_PLAN,
        CHECK_DATA_CONFLICTS,
        READ_VALIDATION_OUTCOMES,
        CREATE_MERGE_APPLICATION,
    ]
    assert harness.before_merge_check.requests == [
        BeforeMergeCheckRequest(
            branch=harness.source_branch, default_branch=harness.destination_branch, plan=plan, user_id=USER_ID
        )
    ]
    assert len(planned_steps(plan)) == 3
    assert writes_after_the_deletion(harness) == [
        (
            CREATE_MERGE_APPLICATION,
            {
                "branch": DEFAULT_BRANCH_NAME,
                "source_branch": BRANCH_NAME,
                "at": Timestamp(MERGE_AT),
                "steps": planned_steps(plan),
                "user_id": USER_ID,
            },
        )
    ]


@dataclass(frozen=True)
class RefusalCase:
    name: str
    refused: Callable[[SchemaBranch], GateHarness]
    refusal_text: str


REFUSAL_CASES: list[RefusalCase] = [
    RefusalCase(name="refused_by_the_plan", refused=refused_by_the_plan, refusal_text=RENAMED_ON_BOTH_BRANCHES_REFUSAL),
    RefusalCase(
        name="refused_by_a_renamed_field", refused=refused_by_a_renamed_field, refusal_text=RENAMED_FIELD_REFUSAL
    ),
    RefusalCase(
        name="refused_by_a_changed_node_of_a_renamed_kind",
        refused=refused_by_a_changed_node_of_a_renamed_kind,
        refusal_text=RENAMED_KIND_NODE_REFUSAL,
    ),
    RefusalCase(
        name="refused_by_a_validation", refused=refused_by_a_validation, refusal_text=FAILED_VALIDATION_REFUSAL
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in REFUSAL_CASES])
async def test_refusal_logs_no_traceback(
    test_case: RefusalCase, equivalence_base_schema: SchemaBranch, caplog: pytest.LogCaptureFixture
) -> None:
    harness = test_case.refused(equivalence_base_schema)

    with (
        caplog.at_level(logging.DEBUG),
        pytest.raises(MergeSchemaChangesRefusedError, match=rf"^{re.escape(test_case.refusal_text)}$"),
    ):
        await harness.check()

    assert len(harness.store.calls_of(CLOSE_MERGE_APPLICATION)) == 1
    assert [record.getMessage() for record in caplog.records if record.exc_info] == []


def test_refusal_text_lists_each_refused_step_then_each_refusal_of_the_merge_as_a_whole() -> None:
    text = build_refusal_text(
        steps=[
            planned_step(schema_change_id="schema-change-1", version=4, summary="infradevice_serial_update"),
            planned_step(
                schema_change_id="schema-change-2",
                version=5,
                summary="infradevice_asset_tag_add",
                refusal=(
                    "Both branches added the attribute 'asset_tag' of 'InfraDevice'. Remove it on the branch, or "
                    "rename it on the branch."
                ),
            ),
            planned_step(
                schema_change_id="schema-change-3",
                version=6,
                summary="infradevice_rack_remove",
                refusal=(
                    "The default branch removed the attribute 'rack' of 'InfraDevice', which the branch changed. "
                    "Remove it on the branch as well."
                ),
            ),
        ],
        refusals=["The default branch renamed the attribute 'model' of 'InfraDevice', whose value the branch changed."],
        validations={},
    )

    assert text == (
        "Schema change 'infradevice_asset_tag_add' (version 5): Both branches added the attribute 'asset_tag' of "
        "'InfraDevice'. Remove it on the branch, or rename it on the branch.\n"
        "Schema change 'infradevice_rack_remove' (version 6): The default branch removed the attribute 'rack' of "
        "'InfraDevice', which the branch changed. Remove it on the branch as well.\n"
        "The default branch renamed the attribute 'model' of 'InfraDevice', whose value the branch changed."
    )


def test_refusal_text_has_one_line_for_two_steps_with_the_same_description_and_refusal() -> None:
    refusal = (
        "Both branches renamed the attribute 'comment' of 'InfraDevice': the branch to 'remark', the default branch "
        "to 'notes'. Make the branch's changes again on a new branch without the rename."
    )

    text = build_refusal_text(
        steps=[
            planned_step(
                schema_change_id="schema-change-1", version=4, summary="infradevice_comment_update", refusal=refusal
            ),
            planned_step(
                schema_change_id="schema-change-2", version=4, summary="infradevice_comment_update", refusal=refusal
            ),
        ],
        refusals=[],
        validations={},
    )

    assert text == f"Schema change 'infradevice_comment_update' (version 4): {refusal}"


def test_refusal_text_describes_each_validation_that_did_not_pass_then_tells_the_user_to_fix_the_nodes() -> None:
    text = build_refusal_text(
        steps=[
            planned_step(schema_change_id="schema-change-1", version=4, summary="infradevice_serial_update"),
            planned_step(schema_change_id="schema-change-2", version=5, summary="infradevice_asset_tag_add"),
            planned_step(schema_change_id="schema-change-3", version=6, summary="infradevice_rack_remove"),
        ],
        refusals=[],
        validations={
            "schema-change-3": [
                errored_outcome(constraint_name="node.uniqueness_constraints.update", path=DEVICE_UNIQUENESS_PATH)
            ],
            "schema-change-1": [
                passed_outcome(constraint_name="attribute.unique.update", path=SERIAL_UNIQUE_PATH),
                failed_outcome(constraint_name="attribute.optional.update", path=SERIAL_OPTIONAL_PATH, total=12),
            ],
            "schema-change-2": [passed_outcome(constraint_name="attribute.unique.update", path=ASSET_TAG_PATH)],
        },
    )

    assert text == (
        "Schema change 'infradevice_serial_update' (version 4): The validation attribute.optional.update of the "
        "attribute 'serial' of 'InfraDevice' failed for 12 objects.\n"
        "Schema change 'infradevice_rack_remove' (version 6): The validation node.uniqueness_constraints.update of "
        "the kind 'InfraDevice' could not run.\n"
        "Fix the objects that fail these validations, and merge again."
    )


def test_refusal_text_names_the_causes_of_a_validation_by_the_operations_of_its_schema_change() -> None:
    text = build_refusal_text(
        steps=[
            planned_step(
                schema_change_id="schema-change-1",
                version=4,
                summary="infradevice_serial_update_and_1_more",
                operations=(
                    add_element(
                        kind="InfraDevice",
                        section=ATTRIBUTES,
                        definition={"name": "asset_tag", "kind": "Text", "optional": True},
                    ),
                    set_element_property(
                        kind="InfraDevice", section=ATTRIBUTES, name="serial", property_name="optional", value=False
                    ),
                ),
            )
        ],
        refusals=[],
        validations={
            "schema-change-1": [
                failed_outcome(
                    constraint_name="attribute.optional.update",
                    path=SERIAL_OPTIONAL_PATH,
                    total=1,
                    causes=(SchemaItemCause(operation_position=1, cause=SchemaOperationCause.STATED),),
                )
            ]
        },
    )

    assert text == (
        "Schema change 'infradevice_serial_update_and_1_more' (version 4): The validation attribute.optional.update "
        "of the attribute 'serial' of 'InfraDevice' failed for 1 object. Cause: the change of 'optional' on the "
        "attribute 'serial' of 'InfraDevice'.\n"
        "Fix the objects that fail these validations, and merge again."
    )
    assert NODE_VALUE not in text


async def test_check_refuses_a_validation_that_failed_without_a_failing_node_or_an_error(
    equivalence_base_schema: SchemaBranch,
) -> None:
    plan = build_merge_plan(
        base_schema=equivalence_base_schema,
        default_branch_changes=[[LABEL_HEIGHT]],
        branch_changes=[[MAKE_PART_NUMBER_UNIQUE]],
    )
    no_failing_node = replace(
        PART_NUMBER_HAS_DUPLICATES, failing_nodes_total=0, failing_node_ids=(), failing_node_details=()
    )
    harness = build_harness(plan, outcomes={BRANCH_SCHEMA_CHANGE_ID: [no_failing_node]})
    refusal_text = (
        "Schema change 'schema_change_101' (version 101): The validation attribute.unique.update of the attribute "
        "'part_number' of 'TestingDevice' failed for 0 objects.\n"
        "Fix the objects that fail these validations, and merge again."
    )

    with pytest.raises(MergeSchemaChangesRefusedError, match=rf"^{re.escape(refusal_text)}$"):
        await harness.check()

    assert writes_after_the_deletion(harness) == refused_application_calls(harness, error=refusal_text)


@dataclass(frozen=True)
class FailingWriteCase:
    name: str
    failing_write: str
    event: str


FAILING_WRITE_CASES: list[FailingWriteCase] = [
    FailingWriteCase(
        name="create",
        failing_write=CREATE_MERGE_APPLICATION,
        event="merge.schema_gate.refused_application_not_created",
    ),
    FailingWriteCase(
        name="close", failing_write=CLOSE_MERGE_APPLICATION, event="merge.schema_gate.refused_application_not_closed"
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in FAILING_WRITE_CASES])
async def test_check_raises_the_refusal_and_logs_the_error_when_a_write_of_the_refused_application_fails(
    test_case: FailingWriteCase, equivalence_base_schema: SchemaBranch
) -> None:
    harness = refused_by_a_validation(equivalence_base_schema)
    error = DatabaseError(message="Unable to connect to the database")
    if test_case.failing_write == CREATE_MERGE_APPLICATION:
        harness.store.create_error = error
    else:
        harness.store.close_error = error

    with (
        capture_logs() as logs,
        pytest.raises(MergeSchemaChangesRefusedError, match=rf"^{re.escape(FAILED_VALIDATION_REFUSAL)}$"),
    ):
        await harness.check()

    assert [(entry["event"], entry["exc_info"]) for entry in logs] == [(test_case.event, True)]
    assert len(harness.store.calls_of(CREATE_MERGE_APPLICATION)) == 1
    assert len(harness.store.calls_of(CLOSE_MERGE_APPLICATION)) == (
        1 if test_case.failing_write == CLOSE_MERGE_APPLICATION else 0
    )
