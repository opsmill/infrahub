from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub.core.branch import Branch
from infrahub.core.merge.constraints import ConflictedField
from infrahub.core.migrations.schema.node_scope import BranchDiffNodesScope, CreatedNodesScope, MigrationScopeSelector
from infrahub.core.models import SchemaUpdateConstraintInfo
from infrahub.core.schema_change.before_merge.models import BeforeMergeFacts
from infrahub.core.schema_change.before_merge.reader import BeforeMergeReader
from infrahub.core.schema_change.enums import SchemaChangeSource, SchemaChangeStatus
from infrahub.core.schema_change.models import SchemaChange
from infrahub.core.schema_change.replay.conflict_resolutions import ConflictSide
from infrahub.core.schema_change.replay.renamed_field_detector import RenamedFieldRefusal
from infrahub.core.schema_change.replay.renamed_kind_node_detector import RenamedKindNodeRefusal
from infrahub.core.schema_change.repository import StagedSchemaChangeState
from infrahub.core.timestamp import Timestamp
from tests.constants import TestKind
from tests.unit.core.merge.helpers import (
    BRANCHED_FROM,
    SERIAL_UNIQUE_PATH,
    FixedMergeSchemaPlanSource,
    build_merge_plan,
)
from tests.unit.core.schema_change.helpers import DEVICE_SPARE_SFPS_RELATIONSHIP
from tests.unit.core.schema_change.replay.helpers import (
    ATTRIBUTES,
    RELATIONSHIPS,
    attribute_key,
    remove_element,
    set_element_property,
)
from tests.unit.core.schema_change.staging.helpers import FixedStagedSchemaChangeReader, SteppingClock

from .helpers import (
    FixedFieldDetector,
    FixedKindDetector,
    RecordingConstraints,
    RecordingMergeScopes,
)

if TYPE_CHECKING:
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.operations import SchemaOperation


AT = Timestamp("2026-12-07T10:00:00Z")
BRANCH_SCOPE = BranchDiffNodesScope(diff_branch="feature")
DEFAULT_SCOPE = CreatedNodesScope(branches=["main"], created_from=Timestamp(BRANCHED_FROM), created_to=AT)
REMOVE_WEIGHT = remove_element(kind=TestKind.DEVICE, section=ATTRIBUTES, name="weight")


async def test_records_the_staged_change_and_reads_both_scopes_at_one_time(
    equivalence_base_schema: SchemaBranch,
) -> None:
    branch = Branch(name="feature", branched_from=BRANCHED_FROM)
    main = Branch(name="main", is_default=True)
    plan = build_merge_plan(
        base_schema=equivalence_base_schema,
        default_branch_changes=[[REMOVE_WEIGHT]],
        branch_changes=[[remove_element(kind=TestKind.DEVICE, section=ATTRIBUTES, name="height")]],
    )
    staged = StagedSchemaChangeState(
        schema_change=SchemaChange(
            uuid="staged-change",
            branch="feature",
            status=SchemaChangeStatus.STAGED,
            source=SchemaChangeSource.USER,
            summary="Add a field",
            format_version=1,
            created_at=BRANCHED_FROM,
            created_by="author",
            updated_at=BRANCHED_FROM,
            updated_by="author",
        ),
        operations=(),
        running_apply_started_at=None,
    )
    constraints = (SchemaUpdateConstraintInfo(constraint_name="attribute.unique.update", path=SERIAL_UNIQUE_PATH),)
    conflicted = frozenset({ConflictedField(node_id="device-1", field_name="serial")})
    data = RecordingConstraints(constraints=constraints, conflicted_fields=conflicted)
    scopes = RecordingMergeScopes(branch_scope=BRANCH_SCOPE, default_scope=DEFAULT_SCOPE)
    reader = BeforeMergeReader(
        plan_builder=FixedMergeSchemaPlanSource(plan=plan, order=[]),
        renamed_field_detector=FixedFieldDetector(refusals=[]),
        renamed_kind_detector=FixedKindDetector(refusals=[]),
        schema_changes=FixedStagedSchemaChangeReader(staged={"feature": staged}),
        constraint_reader=data,
        scope_resolver=scopes,
        scope_selector=MigrationScopeSelector(),
        clock=SteppingClock(start=AT, step_seconds=1),
    )

    reading = await reader.read(source_branch=branch, destination_branch=main)

    assert (
        reading.refusals
        == reading.merge_refusals
        == (
            "A schema change is staged on branch 'feature'. Apply it with SchemaChangeStagedApply or discard it with "
            "SchemaChangeStagedDiscard before you merge the branch.",
        )
    )
    assert reading.facts == BeforeMergeFacts(
        calculated_at=AT,
        branched_from=Timestamp(BRANCHED_FROM),
        schema_hash="branch-hash",
        default_branch_schema_hash="default-hash",
        branch_version=101,
        default_branch_version=1,
        staged_schema_change_id="staged-change",
        resolutions_hash="selection-hash",
    )
    assert scopes.requests == [(branch, main, AT)]
    assert data.plans == [plan.plan]
    assert (reading.constraints, reading.conflicted_fields) == (constraints, conflicted)
    assert scopes.resolved == [BRANCH_SCOPE, DEFAULT_SCOPE]
    assert reading.default_on_branch_node_ids == ("branch-node",)
    assert reading.branch_on_default_node_ids == ("default-node",)


async def test_refused_plan_keeps_both_rename_counts_and_original_messages_without_data_constraints(
    equivalence_base_schema: SchemaBranch,
) -> None:
    plan = build_merge_plan(
        base_schema=equivalence_base_schema,
        default_branch_changes=[[REMOVE_WEIGHT]],
        branch_changes=[
            [
                set_element_property(
                    kind=TestKind.DEVICE, section=ATTRIBUTES, name="weight", property_name="label", value="Mass"
                )
            ]
        ],
    )
    assert plan.plan.final_schema is None
    field = RenamedFieldRefusal(
        field=attribute_key(kind=TestKind.DEVICE, name="serial"),
        new_name="serial_number",
        renamed_by=ConflictSide.DEFAULT_BRANCH,
        schema_change=plan.plan.default_on_branch[0].schema_change,
        node_ids=("device-1",),
        nodes_total=2,
    )
    kind = RenamedKindNodeRefusal(
        kind=TestKind.TAG,
        new_name="TestingLabel",
        renamed_by=ConflictSide.DEFAULT_BRANCH,
        node_ids=("tag-1",),
        nodes_total=1,
    )
    data = RecordingConstraints()
    reader = BeforeMergeReader(
        plan_builder=FixedMergeSchemaPlanSource(plan=plan, order=[]),
        renamed_field_detector=FixedFieldDetector(refusals=[field]),
        renamed_kind_detector=FixedKindDetector(refusals=[kind]),
        schema_changes=FixedStagedSchemaChangeReader(staged={}),
        constraint_reader=data,
        scope_resolver=RecordingMergeScopes(branch_scope=BRANCH_SCOPE, default_scope=DEFAULT_SCOPE),
        scope_selector=MigrationScopeSelector(),
        clock=SteppingClock(start=AT, step_seconds=1),
    )

    reading = await reader.read(source_branch=Branch(name="feature"), destination_branch=Branch(name="main"))

    assert reading.refusals == (field.count_message, kind.count_message)
    assert "2 nodes" in reading.refusals[0]
    assert "device-1" not in reading.refusals[0]
    assert "1 node" in reading.refusals[1]
    assert "tag-1" not in reading.refusals[1]
    assert reading.merge_refusals == (field.message, kind.message)
    assert reading.facts.staged_schema_change_id is None
    assert (reading.constraints, reading.conflicted_fields) == ((), frozenset())
    assert data.plans == []


@dataclass(frozen=True)
class ScopeCase:
    name: str
    on_default: tuple[SchemaOperation, ...]
    on_branch: tuple[SchemaOperation, ...]
    expected: tuple[BranchDiffNodesScope | CreatedNodesScope, ...]


REMOVE_SPARES = remove_element(kind=TestKind.DEVICE, section=RELATIONSHIPS, name=DEVICE_SPARE_SFPS_RELATIONSHIP)
SCOPE_CASES = (
    ScopeCase(name="empty", on_default=(), on_branch=(), expected=()),
    ScopeCase(name="default_on_branch", on_default=(REMOVE_WEIGHT,), on_branch=(), expected=(BRANCH_SCOPE,)),
    ScopeCase(name="branch_on_default", on_default=(), on_branch=(REMOVE_WEIGHT,), expected=(DEFAULT_SCOPE,)),
    ScopeCase(name="relationship_removal_runs_on_all_nodes", on_default=(), on_branch=(REMOVE_SPARES,), expected=()),
)


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in SCOPE_CASES])
async def test_resolves_only_the_scopes_needed_by_planned_migrations(
    equivalence_base_schema: SchemaBranch, case: ScopeCase
) -> None:
    plan = build_merge_plan(
        base_schema=equivalence_base_schema,
        default_branch_changes=[case.on_default] if case.on_default else [],
        branch_changes=[case.on_branch] if case.on_branch else [],
    )
    scopes = RecordingMergeScopes(branch_scope=BRANCH_SCOPE, default_scope=DEFAULT_SCOPE)
    reader = BeforeMergeReader(
        plan_builder=FixedMergeSchemaPlanSource(plan=plan, order=[]),
        renamed_field_detector=FixedFieldDetector(refusals=[]),
        renamed_kind_detector=FixedKindDetector(refusals=[]),
        schema_changes=FixedStagedSchemaChangeReader(staged={}),
        constraint_reader=RecordingConstraints(),
        scope_resolver=scopes,
        scope_selector=MigrationScopeSelector(),
        clock=SteppingClock(start=AT, step_seconds=1),
    )

    reading = await reader.read(source_branch=Branch(name="feature"), destination_branch=Branch(name="main"))

    assert tuple(scopes.resolved) == case.expected
    assert reading.default_on_branch_node_ids == (("branch-node",) if BRANCH_SCOPE in case.expected else ())
    assert reading.branch_on_default_node_ids == (("default-node",) if DEFAULT_SCOPE in case.expected else ())
