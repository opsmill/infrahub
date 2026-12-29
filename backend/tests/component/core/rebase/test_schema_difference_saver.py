"""The save of the schema difference of a step on a branch whose graph is rebased."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from infrahub.core.initialization import create_branch
from infrahub.core.merge.schema_gate import MergeSchemaGateResult
from infrahub.core.merge.stored_schema_reader import DatabaseStoredSchemaReader
from infrahub.core.migrations.schema.node_scope import CreatedNodesScope
from infrahub.core.rebase.final_check import RebaseFinalCheck
from infrahub.core.rebase.schema_difference_saver import DatabaseStoredSchemaStore, SchemaDifferenceSaver
from infrahub.core.rebase.step_migrator import RebaseStepMigrator
from infrahub.core.rebase.stored_schema_updater import StoredSchemaUpdater
from infrahub.core.registry import registry
from infrahub.core.schema import SchemaRoot
from infrahub.core.schema.migration_runner import MigrationExecutor, SchemaUpdateMigrationRunner
from infrahub.core.schema_change.candidate_comparer import SchemaCandidateComparer
from infrahub.core.schema_change.schema_processor import SavedSchemaProcessor
from infrahub.core.timestamp import Timestamp
from infrahub.database.validation import verify_graph
from infrahub.workflows.catalogue import SCHEMA_APPLY_MIGRATION
from tests.adapters.migration_recorder import RecordingMigrationRecordCreator
from tests.adapters.workflow import WorkflowRecorder
from tests.component.core.rebase.helpers import USER_ID, build_context, plan_rebase
from tests.helpers.branch_edges import read_edges
from tests.helpers.branch_rebase import rebase_branch_graph
from tests.helpers.final_check_doubles import RecordingFinalCheck
from tests.helpers.schema_load import (
    attribute_id,
    kind_definition,
    load_schema_on_branch,
    renamed_attribute,
    schema_file,
)

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase

WIDGET_KIND = "TestingWidget"
APPLICATION_ID = "2b6f1d80-7c3e-4a95-9d14-6e0f8a7b5c21"
STEP_ID = "7f0c2d5e-93ab-4b1e-8c44-1f6a0b7d2e90"
NAME = {"name": "name", "kind": "Text", "unique": True}
COLOR = {"name": "color", "kind": "Text", "optional": True}
SIZE = {"name": "size", "kind": "Number", "optional": True}


def _widget_schema(*attributes: dict[str, Any], **properties: Any) -> SchemaRoot:
    return SchemaRoot(**schema_file(kind_definition("Widget", attributes=attributes, **properties)))


class TestSaveOfASchemaDifferenceOnARebasedBranch:
    async def test_steps_write_the_new_name_of_a_renamed_attribute_and_leave_the_planned_schema(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, register_core_schema_db_scope_class: None
    ) -> None:
        default_branch = default_branch_scope_class
        await load_schema_on_branch(db=db, branch=default_branch, schema=_widget_schema(NAME, COLOR))
        branch = await create_branch(db=db, branch_name="named-by-color")
        await load_schema_on_branch(db=db, branch=branch, schema=_widget_schema(SIZE))
        await load_schema_on_branch(
            db=db, branch=branch, schema=_widget_schema(human_friendly_id=["name__value", "color__value"])
        )
        size_id = attribute_id(branch=branch, kind=WIDGET_KIND, name="size")
        shade = renamed_attribute(branch=default_branch, kind=WIDGET_KIND, attribute=COLOR, new_name="shade")
        await load_schema_on_branch(db=db, branch=default_branch, schema=_widget_schema(shade))
        plan = await plan_rebase(db=db, branch=branch, default_branch=default_branch)
        rebase_at = Timestamp()
        await rebase_branch_graph(db=db, branch=branch, at=rebase_at)
        edges_after_rebase = await read_edges(db=db, branch_name=branch.name)
        # The migrations report to a stored step, which this branch does not have, so they are recorded and not run.
        workflow = WorkflowRecorder()
        workflow.execute_results[SCHEMA_APPLY_MIGRATION.name] = []
        saver = SchemaDifferenceSaver(
            schema_store=DatabaseStoredSchemaStore(db=db, schema_manager=registry.schema),
            schema_updater=StoredSchemaUpdater(),
            step_migrator=RebaseStepMigrator(
                migration_runner=SchemaUpdateMigrationRunner(
                    executor=MigrationExecutor.WORKFLOW,
                    record_store=RecordingMigrationRecordCreator(),
                    workflow=workflow,
                ),
                schema_manager=registry.schema,
            ),
        )

        step_ats: list[Timestamp] = []
        for step in plan.plan.branch_on_default:
            step_ats.append(Timestamp())
            await saver.save_and_migrate(
                step_id=STEP_ID,
                step=step,
                target_branch=branch,
                at=step_ats[-1],
                node_scope=CreatedNodesScope(
                    branches=[default_branch.name], created_from=rebase_at, created_to=rebase_at
                ),
                operation_ats=[rebase_at, *step_ats[:-1]],
                context=build_context(default_branch=default_branch),
                user_id=USER_ID,
            )

        assert len(step_ats) == 2
        new_edges = [
            edge
            for edge_id, edge in (await read_edges(db=db, branch_name=branch.name)).items()
            if edge_id not in edges_after_rebase
        ]
        assert {edge.properties["from"] for edge in new_edges} == {step_ats[1].to_string()}
        stored = await registry.schema.load_schema_from_db(db=db, branch=branch)
        widget = stored.get_node(name=WIDGET_KIND, duplicate=False)
        assert widget.human_friendly_id == ["name__value", "shade__value"]
        assert sorted(widget.attribute_names) == ["name", "shade", "size"]
        assert widget.get_attribute(name="size").id == size_id
        await RebaseFinalCheck(
            schema_reader=DatabaseStoredSchemaReader(db=db, schema_manager=registry.schema),
            schema_processor=SavedSchemaProcessor(),
            schema_comparer=SchemaCandidateComparer(),
            schema_manager=registry.schema,
            branch=branch,
            data_check=RecordingFinalCheck(),
        ).check(
            application_id=APPLICATION_ID,
            gate_result=MergeSchemaGateResult(plan=plan, application_id=APPLICATION_ID, step_ids=()),
            step_timestamps=step_ats,
        )
        assert registry.schema.get_schema_branch(name=branch.name).get_hash() == stored.get_hash()
        await verify_graph(db=db)
