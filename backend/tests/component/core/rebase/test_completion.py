"""The completion of a rebase: the stored schema changes of the branch and the status of the application."""

from __future__ import annotations

import re
from dataclasses import replace
from typing import TYPE_CHECKING, Any
from uuid import uuid4

import pytest
from graphql import graphql

from infrahub import lock
from infrahub.core.initialization import create_branch
from infrahub.core.merge.schema_gate import MergeSchemaGateResult
from infrahub.core.rebase.completion import REBASE_COMPLETION_FAILED_PART, RebaseCompletion
from infrahub.core.registry import registry
from infrahub.core.schema import SchemaRoot
from infrahub.core.schema_change.enums import SchemaChangeEdgeType, SchemaOperationType
from infrahub.core.schema_change.factory import build_rebase_application_repository, build_schema_change_repository
from infrahub.core.schema_change.repository import AppliedSchemaChangeRange
from infrahub.core.timestamp import Timestamp
from infrahub.database.validation import verify_graph
from infrahub.exceptions import MergeSchemaStepFailedError
from infrahub.graphql.initialization import prepare_graphql_params
from tests.component.core.rebase.helpers import USER_ID, plan_rebase
from tests.helpers.branch_rebase import rebase_branch_graph
from tests.helpers.schema_change import read_schema_change_records
from tests.helpers.schema_load import kind_definition, load_schema_on_branch, renamed_attribute, schema_file

if TYPE_CHECKING:
    from infrahub.auth.session import AccountSession
    from infrahub.core.branch import Branch
    from infrahub.core.merge.schema_plan_builder import MergeSchemaPlan
    from infrahub.core.schema_change.replay.planner import StoredSchemaChange
    from infrahub.database import InfrahubDatabase

WIDGET_KIND = "TestingWidget"
RACK_KIND = "TestingRack"
NAME = {"name": "name", "kind": "Text", "unique": True}
COLOR = {"name": "color", "kind": "Text", "optional": True}
SIZE = {"name": "size", "kind": "Number", "optional": True}
WEIGHT = {"name": "weight", "kind": "Number", "optional": True}

REBASE_APPLICATION_QUERY = """
query($branch: String!) {
  InfrahubSchemaChangeRebaseApplication(branch: $branch) {
    id
    status
    steps {
      edges {
        node {
          direction
          status
          summary
          schema_change { id }
          left_out_operations { reason operation { operation_type kind element_name } }
        }
      }
    }
  }
}
"""


async def _load(db: InfrahubDatabase, branch: Branch, *nodes: dict[str, Any]) -> None:
    await load_schema_on_branch(db=db, branch=branch, schema=SchemaRoot(**schema_file(*nodes)))


def _widget(*attributes: dict[str, Any]) -> dict[str, Any]:
    return kind_definition("Widget", attributes=attributes)


async def _applied_schema_changes(db: InfrahubDatabase, branch: Branch) -> tuple[StoredSchemaChange, ...]:
    applied = await build_schema_change_repository(db=db).list_applied_schema_changes(
        ranges=[AppliedSchemaChangeRange(branch=branch.name)]
    )
    return applied[branch.name].schema_changes


async def _start_application(
    db: InfrahubDatabase, branch: Branch, default_branch: Branch, plan: MergeSchemaPlan, branched_from: Timestamp
) -> MergeSchemaGateResult:
    """Store the application of a rebase whose graph part has run, with each step that has an operation applied."""
    rebase_at = Timestamp(branch.get_branched_from())
    steps = [*plan.plan.default_on_branch, *plan.plan.branch_on_default]
    applications = build_rebase_application_repository(db=db)
    created = await applications.create_merge_application(
        target_branch=branch.name,
        source_branch=default_branch.name,
        branched_from=branched_from,
        at=rebase_at,
        steps=steps,
        user_id=USER_ID,
    )
    for position, (step_id, step) in enumerate(zip(created.step_ids, steps, strict=True), start=1):
        if step.operations:
            assert await applications.mark_step_running(step_id=step_id, at=rebase_at.add(microseconds=position))
            assert await applications.mark_step_applied(step_id=step_id)
    return MergeSchemaGateResult(plan=plan, application_id=created.application_id, step_ids=created.step_ids)


def _build_completion(db: InfrahubDatabase, branch: Branch, default_branch: Branch) -> RebaseCompletion:
    return RebaseCompletion(
        db=db,
        lock_registry=lock.registry,
        branch=branch,
        default_branch=default_branch,
    )


@pytest.fixture(scope="class")
async def default_branch_with_widgets(
    db: InfrahubDatabase, default_branch_scope_class: Branch, register_core_schema_db_scope_class: None
) -> Branch:
    await _load(db, default_branch_scope_class, _widget(NAME, COLOR, SIZE))
    return default_branch_scope_class


class TestCompletionOfARebase:
    async def test_completion_that_fails_after_its_first_write_leaves_every_record_as_it_was(
        self, db: InfrahubDatabase, default_branch_with_widgets: Branch
    ) -> None:
        """The application owns a schema change that was built for the branch, and the plan lacks a position of the next one."""
        default_branch = default_branch_with_widgets
        branch = await create_branch(db=db, branch_name="failed-completion")
        await _load(db, branch, _widget(WEIGHT))
        await _load(db, branch, _widget({**COLOR, "label": "Paint"}))
        branched_from = Timestamp(branch.get_branched_from())
        plan = await plan_rebase(db=db, branch=branch, default_branch=default_branch)
        stored, last = plan.plan.branch_on_default
        built = replace(
            stored, schema_change=replace(stored.schema_change, schema_change_id=str(uuid4()), version=None)
        )
        await rebase_branch_graph(db=db, branch=branch)
        gate_result = await _start_application(
            db=db,
            branch=branch,
            default_branch=default_branch,
            plan=replace(plan, plan=replace(plan.plan, branch_on_default=(built, last))),
            branched_from=branched_from,
        )
        assert gate_result.application_id is not None
        plan_without_a_position = replace(
            plan, plan=replace(plan.plan, branch_on_default=(built, replace(last, operation_positions=())))
        )
        before = await read_schema_change_records(db=db)
        step_timestamps = [Timestamp()]

        with pytest.raises(MergeSchemaStepFailedError, match=re.escape(REBASE_COMPLETION_FAILED_PART)) as exc_info:
            await _build_completion(db=db, branch=branch, default_branch=default_branch).complete(
                application_id=gate_result.application_id,
                gate_result=replace(gate_result, plan=plan_without_a_position),
                step_timestamps=step_timestamps,
                user_id=USER_ID,
            )

        assert isinstance(exc_info.value.__cause__, ValueError)
        assert list(exc_info.value.step_timestamps) == step_timestamps
        assert before[gate_result.application_id].properties["status"] == "running"
        assert "branch" not in before[built.schema_change.schema_change_id].properties
        assert await read_schema_change_records(db=db) == before

    async def test_completion_of_an_application_that_is_not_stored_raises_and_writes_nothing(
        self, db: InfrahubDatabase, default_branch_with_widgets: Branch
    ) -> None:
        default_branch = default_branch_with_widgets
        branch = await create_branch(db=db, branch_name="application-not-stored")
        await _load(db, branch, _widget(WEIGHT))
        plan = await plan_rebase(db=db, branch=branch, default_branch=default_branch)
        before = await read_schema_change_records(db=db)
        missing_id = str(uuid4())

        with pytest.raises(MergeSchemaStepFailedError, match=re.escape(REBASE_COMPLETION_FAILED_PART)):
            await _build_completion(db=db, branch=branch, default_branch=default_branch).complete(
                application_id=missing_id,
                gate_result=MergeSchemaGateResult(plan=plan, application_id=missing_id, step_ids=()),
                step_timestamps=[],
                user_id=USER_ID,
            )

        assert await read_schema_change_records(db=db) == before

    async def test_completion_leaves_the_schema_changes_of_the_plan_and_an_applied_application_that_names_what_it_left_out(
        self, db: InfrahubDatabase, default_branch_with_widgets: Branch, session_admin_scope_class: AccountSession
    ) -> None:
        default_branch = default_branch_with_widgets
        rack = kind_definition("Rack", attributes=[NAME])
        branch = await create_branch(db=db, branch_name="planned")
        await _load(db, branch, rack)
        await _load(db, branch, _widget({**COLOR, "label": "Paint"}, {**SIZE, "state": "absent"}))
        await _load(db, branch, _widget(WEIGHT))
        added_rack, changed_widget, added_weight = await _applied_schema_changes(db=db, branch=branch)
        assert len(changed_widget.operations) == 2
        await _load(db, default_branch, rack)
        await _load(
            db,
            default_branch,
            _widget(
                renamed_attribute(branch=default_branch, kind=WIDGET_KIND, attribute=COLOR, new_name="shade"),
                {**SIZE, "state": "absent"},
            ),
        )
        *_, last_on_default_branch = await _applied_schema_changes(db=db, branch=default_branch)
        branched_from = Timestamp(branch.get_branched_from())
        plan = await plan_rebase(db=db, branch=branch, default_branch=default_branch)
        assert plan.plan.refusals == []
        await rebase_branch_graph(db=db, branch=branch)
        gate_result = await _start_application(
            db=db, branch=branch, default_branch=default_branch, plan=plan, branched_from=branched_from
        )
        assert gate_result.application_id is not None

        await _build_completion(db=db, branch=branch, default_branch=default_branch).complete(
            application_id=gate_result.application_id,
            gate_result=gate_result,
            step_timestamps=[Timestamp()],
            user_id=USER_ID,
        )

        rebased_widget, rebased_weight = await _applied_schema_changes(db=db, branch=branch)
        assert (rebased_widget.schema_change_id, rebased_widget.version, rebased_widget.summary) == (
            changed_widget.schema_change_id,
            last_on_default_branch.version + 1,
            "testingwidget_shade_update",
        )
        (label_operation,) = rebased_widget.operations
        assert (label_operation.element_name, label_operation.property_name, label_operation.value) == (
            "shade",
            "label",
            "Paint",
        )
        assert (rebased_weight.schema_change_id, rebased_weight.version, rebased_weight.operations) == (
            added_weight.schema_change_id,
            last_on_default_branch.version + 2,
            added_weight.operations,
        )
        records = await read_schema_change_records(db=db)
        parent_edge = SchemaChangeEdgeType.SCHEMA_CHANGE_HAS_PARENT.value
        assert records[changed_widget.schema_change_id].peers(parent_edge) == [last_on_default_branch.schema_change_id]
        assert records[added_weight.schema_change_id].peers(parent_edge) == [changed_widget.schema_change_id]
        assert added_rack.schema_change_id not in records

        gql_params = await prepare_graphql_params(
            db=db, branch=default_branch, account_session=session_admin_scope_class
        )
        result = await graphql(
            schema=gql_params.schema,
            source=REBASE_APPLICATION_QUERY,
            context_value=gql_params.context,
            root_value=None,
            variable_values={"branch": branch.name},
        )
        assert result.errors is None
        assert result.data is not None
        application = result.data["InfrahubSchemaChangeRebaseApplication"]
        assert (application["id"], application["status"]) == (gate_result.application_id, "APPLIED")
        assert [
            edge["node"] for edge in application["steps"]["edges"] if edge["node"]["direction"] == "BRANCH_ON_DEFAULT"
        ] == [
            {
                "direction": "BRANCH_ON_DEFAULT",
                "status": "SKIPPED",
                "summary": added_rack.summary,
                "schema_change": None,
                "left_out_operations": [
                    {
                        "reason": "ALREADY_EXISTS_ON_DEFAULT_BRANCH",
                        "operation": {
                            "operation_type": SchemaOperationType.NODE_ADD.name,
                            "kind": RACK_KIND,
                            "element_name": None,
                        },
                    }
                ],
            },
            {
                "direction": "BRANCH_ON_DEFAULT",
                "status": "APPLIED",
                "summary": changed_widget.summary,
                "schema_change": {"id": changed_widget.schema_change_id},
                "left_out_operations": [
                    {
                        "reason": "ALREADY_REMOVED_ON_DEFAULT_BRANCH",
                        "operation": {
                            "operation_type": SchemaOperationType.ELEMENT_REMOVE.name,
                            "kind": WIDGET_KIND,
                            "element_name": "size",
                        },
                    }
                ],
            },
            {
                "direction": "BRANCH_ON_DEFAULT",
                "status": "APPLIED",
                "summary": added_weight.summary,
                "schema_change": {"id": added_weight.schema_change_id},
                "left_out_operations": [],
            },
        ]

        registry.schema.set_schema_branch(
            name=branch.name, schema=await registry.schema.load_schema_from_db(db=db, branch=branch)
        )
        await _load(db, default_branch, kind_definition("Rack", label="Cabinet"))
        next_plan = await plan_rebase(db=db, branch=branch, default_branch=default_branch)
        assert next_plan.plan.refusals == []
        assert [step.operations for step in next_plan.plan.branch_on_default] == [
            rebased_widget.operations,
            rebased_weight.operations,
        ]
        await verify_graph(db=db)
