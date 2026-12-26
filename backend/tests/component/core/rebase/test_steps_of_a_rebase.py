"""The components of a rebase with steps, working together on a branch that changed the schema as the default branch did."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, override

import pytest

from infrahub import lock
from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.constants import InfrahubKind
from infrahub.core.diff.coordinator import DiffCoordinator
from infrahub.core.diff.repository.repository import DiffRepository
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.merge.application_closer import FailedMergeApplication
from infrahub.core.merge.rollback_handler import PreMergeState
from infrahub.core.merge.schema_step_applier import MergeSchemaStepApplier, StepsFinalCheck
from infrahub.core.merge.stored_schema_reader import DatabaseStoredSchemaReader
from infrahub.core.node import Node
from infrahub.core.node.resource_manager.number_pool import CoreNumberPool
from infrahub.core.rebase.constants import REBASE_EDGE_BATCH_SIZE
from infrahub.core.rebase.factory import (
    build_rebase_rollback_handler,
    build_rebase_schema_gate,
    build_rebase_step_applier,
)
from infrahub.core.rebase.graph_rebaser import BranchGraphRebaser
from infrahub.core.rebase.schema_before_rebase_reader import SchemaBeforeRebaseReader
from infrahub.core.rebase.state_store import RebaseBranchStateStore
from infrahub.core.registry import registry
from infrahub.core.schema import SchemaRoot
from infrahub.core.schema_change.enums import SchemaChangeApplicationStatus, SchemaChangeStepStatus
from infrahub.core.schema_change.factory import build_rebase_application_repository
from infrahub.core.timestamp import Timestamp
from infrahub.database.validation import verify_graph
from infrahub.dependencies.registry import get_component_registry
from infrahub.exceptions import MergeFinalCheckFailedError
from tests.component.core.rebase.helpers import USER_ID, build_context, read_hash_of_schema_in_database
from tests.helpers.branch_state import read_branch_state
from tests.helpers.schema_load import kind_definition, load_schema_on_branch, renamed_attribute, schema_file

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.merge.schema_gate import MergeSchemaGateResult
    from infrahub.core.schema_change.merge_application_repository import MergeApplicationRecord
    from infrahub.database import InfrahubDatabase

WIDGET_KIND = "TestingWidget"
NAME = {"name": "name", "kind": "Text"}
COLOR = {"name": "color", "kind": "Text", "optional": True}
SIZE = {"name": "size", "kind": "Number", "optional": True, "default_value": 3}
NUMBER = {
    "name": "number",
    "kind": "NumberPool",
    "optional": False,
    "read_only": True,
    "parameters": {"start_range": 10, "end_range": 20},
}
ROLLED_BACK_ERROR = "The rebase was rolled back."
NOT_ROLLED_BACK_ERROR = "The rebase was not rolled back."


@dataclass(frozen=True)
class ChangedBranch:
    """A branch and a default branch that each applied one schema change and created a widget after the branch was created."""

    branch: Branch
    widget_ids: dict[str, str]
    """The ID of each widget, by its name."""


@dataclass(frozen=True)
class MovedBranch:
    """A branch whose plan the gate accepted, and that the graph rebase moved to the rebase time."""

    gate_result: MergeSchemaGateResult
    branched_from: Timestamp
    """The `branched_from` of the branch from before the rebase."""

    rebase_at: Timestamp


class FailingFinalCheck(StepsFinalCheck):
    """A final check that always finds a widget schema that is not the planned one."""

    @override
    async def check(
        self, *, application_id: str, gate_result: MergeSchemaGateResult, step_timestamps: Sequence[Timestamp]
    ) -> None:
        raise MergeFinalCheckFailedError(outcomes=(), differing_kinds=[WIDGET_KIND], step_timestamps=step_timestamps)


async def _create_widget(db: InfrahubDatabase, branch: Branch, name: str, color: str) -> str:
    widget = await Node.init(db=db, schema=WIDGET_KIND, branch=branch)
    await widget.new(db=db, name=name, color=color)
    await widget.save(db=db)
    return widget.id


def _widget_schema(*attributes: dict[str, Any], **properties: Any) -> SchemaRoot:
    return SchemaRoot(**schema_file(kind_definition("Widget", attributes=attributes, **properties)))


async def _diff_repository(db: InfrahubDatabase, branch: Branch) -> DiffRepository:
    return await get_component_registry().get_component(DiffRepository, db=db, branch=branch)


async def _check_and_move(db: InfrahubDatabase, default_branch: Branch, branch: Branch) -> MovedBranch:
    """Start the rebase, run its gate on an updated diff, and move the branch to the rebase time."""
    branched_from = Timestamp(branch.get_branched_from())
    state_store = RebaseBranchStateStore(db=db, branch_registry=registry)
    await state_store.start(branch=branch, at=Timestamp())
    coordinator = await get_component_registry().get_component(DiffCoordinator, db=db, branch=branch)
    rebase_at = (await coordinator.update_branch_diff(base_branch=default_branch, diff_branch=branch)).to_time

    gate_result = await build_rebase_schema_gate(
        db=db,
        branch=branch,
        default_branch=default_branch,
        branched_from=branched_from,
        diff_repository=await _diff_repository(db=db, branch=branch),
        schema_manager=registry.schema,
    ).check(merge_at=rebase_at, user_id=USER_ID)

    await BranchGraphRebaser(db=db, batch_size=REBASE_EDGE_BATCH_SIZE).move(branch=branch, at=rebase_at)
    branch.branched_from = rebase_at.to_string()
    await branch.save(db=db)
    state_store.cache_branch_object(branch=branch)
    return MovedBranch(gate_result=gate_result, branched_from=branched_from, rebase_at=rebase_at)


async def _build_applier(
    db: InfrahubDatabase, default_branch: Branch, branch: Branch, moved: MovedBranch
) -> MergeSchemaStepApplier:
    return build_rebase_step_applier(
        db=db,
        branch=branch,
        default_branch=default_branch,
        branched_from=moved.branched_from,
        diff_repository=await _diff_repository(db=db, branch=branch),
        schema_manager=registry.schema,
        lock_registry=lock.registry,
    )


async def _read_application(db: InfrahubDatabase, branch: Branch, moved: MovedBranch) -> MergeApplicationRecord:
    application = await build_rebase_application_repository(db=db).get_merge_application(
        branch=branch.name, merge_at=moved.rebase_at
    )
    assert application is not None
    assert application.application.uuid == moved.gate_result.application_id
    return application


class TestStepsOfARebase:
    """The tests run in order on one branch: the first rebase is rolled back, and the second one ends."""

    @pytest.fixture(scope="class")
    async def changed(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, register_core_schema_db_scope_class: None
    ) -> ChangedBranch:
        """Give each side a schema change whose migrations write to the nodes that the other side created."""
        registry.node[InfrahubKind.NUMBERPOOL] = CoreNumberPool
        main = default_branch_scope_class
        await load_schema_on_branch(db=db, branch=main, schema=_widget_schema(NAME, COLOR))
        widget_ids = {"first": await _create_widget(db=db, branch=main, name="first", color="blue")}
        branch = await create_branch(db=db, branch_name="sized-widgets")
        widget_ids["of-the-branch"] = await _create_widget(db=db, branch=branch, name="of-the-branch", color="red")
        widget_ids["of-the-default-branch"] = await _create_widget(
            db=db, branch=main, name="of-the-default-branch", color="green"
        )
        await load_schema_on_branch(
            db=db, branch=branch, schema=_widget_schema(SIZE, human_friendly_id=["name__value", "color__value"])
        )
        shade = renamed_attribute(branch=main, kind=WIDGET_KIND, attribute=COLOR, new_name="shade")
        await load_schema_on_branch(db=db, branch=main, schema=_widget_schema(shade, NUMBER))
        return ChangedBranch(branch=branch, widget_ids=widget_ids)

    async def test_rollback_after_the_steps_gives_the_branch_its_schema_and_its_graph_from_before_the_rebase(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, changed: ChangedBranch
    ) -> None:
        branch = changed.branch
        before = await read_branch_state(db=db, branch_name=branch.name)
        assert before.schema_hash is not None
        assert await read_hash_of_schema_in_database(db=db, branch_name=branch.name) == before.schema_hash.main
        schema_changed_at = branch.schema_changed_at
        moved = await _check_and_move(db=db, default_branch=default_branch_scope_class, branch=branch)
        applier = await _build_applier(db=db, default_branch=default_branch_scope_class, branch=branch, moved=moved)
        failing_applier = MergeSchemaStepApplier(
            step_runner=applier.step_runner,
            scope_resolver=applier.scope_resolver,
            records=applier.records,
            metadata_store=applier.metadata_store,
            final_check=FailingFinalCheck(),
            completion=applier.completion,
            schema_manager=applier.schema_manager,
            branches=applier.branches,
            clock=applier.clock,
        )
        with pytest.raises(MergeFinalCheckFailedError, match=WIDGET_KIND) as exc_info:
            await failing_applier.apply(
                gate_result=moved.gate_result,
                merge_at=moved.rebase_at,
                context=build_context(default_branch=default_branch_scope_class),
                user_id=USER_ID,
            )
        assert len(exc_info.value.step_timestamps) == 2
        assert await read_hash_of_schema_in_database(db=db, branch_name=branch.name) != before.schema_hash.main

        is_rolled_back = await build_rebase_rollback_handler(
            db=db,
            branch=branch,
            schema_reader=SchemaBeforeRebaseReader(
                schema_reader=DatabaseStoredSchemaReader(db=db, schema_manager=registry.schema),
                branched_from=moved.branched_from,
            ),
            graph_rebaser=BranchGraphRebaser(db=db, batch_size=REBASE_EDGE_BATCH_SIZE),
            state_store=RebaseBranchStateStore(db=db, branch_registry=registry),
            schema_manager=registry.schema,
            log=logging.getLogger(__name__),
        ).rollback(
            step_timestamps=exc_info.value.step_timestamps,
            pre_merge_state=PreMergeState(
                captured_at=moved.rebase_at,
                target_schema_changed_at=schema_changed_at,
                source_branched_from=moved.branched_from.to_string(),
            ),
            application=FailedMergeApplication(
                record=await _read_application(db=db, branch=branch, moved=moved),
                reverted_status=SchemaChangeApplicationStatus.ROLLED_BACK,
                reverted_error=ROLLED_BACK_ERROR,
                failed_error=NOT_ROLLED_BACK_ERROR,
            ),
            user_id=USER_ID,
        )

        assert is_rolled_back
        assert await read_branch_state(db=db, branch_name=branch.name) == before
        assert await read_hash_of_schema_in_database(db=db, branch_name=branch.name) == before.schema_hash.main
        assert registry.schema.get_schema_branch(name=branch.name).get_hash() == before.schema_hash.main
        assert (branch.active_schema_hash.main, branch.schema_changed_at) == (
            before.schema_hash.main,
            schema_changed_at,
        )
        application = (await _read_application(db=db, branch=branch, moved=moved)).application
        assert (application.status, application.error) == (SchemaChangeApplicationStatus.ROLLED_BACK, ROLLED_BACK_ERROR)
        await verify_graph(db=db)

    async def test_steps_migrate_the_nodes_of_both_sides_and_the_application_is_applied(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, changed: ChangedBranch
    ) -> None:
        branch = changed.branch
        moved = await _check_and_move(db=db, default_branch=default_branch_scope_class, branch=branch)
        plan = moved.gate_result.plan.plan
        assert (len(plan.default_on_branch), len(plan.branch_on_default)) == (1, 1)
        applier = await _build_applier(db=db, default_branch=default_branch_scope_class, branch=branch, moved=moved)

        changes = await applier.apply(
            gate_result=moved.gate_result,
            merge_at=moved.rebase_at,
            context=build_context(default_branch=default_branch_scope_class),
            user_id=USER_ID,
        )

        assert changes is not None
        assert WIDGET_KIND in changes.changed
        application = await _read_application(db=db, branch=branch, moved=moved)
        assert application.application.status is SchemaChangeApplicationStatus.APPLIED
        assert [step.status for step in application.steps] == [SchemaChangeStepStatus.APPLIED] * 2

        graph_rebaser = BranchGraphRebaser(db=db, batch_size=REBASE_EDGE_BATCH_SIZE)
        await graph_rebaser.delete_closed_edges(branch=branch, at=moved.rebase_at)
        await graph_rebaser.remove_start_times(branch=branch)
        rebased_schema = registry.schema.get_schema_branch(name=branch.name)
        await RebaseBranchStateStore(db=db, branch_registry=registry).open(
            branch=branch, schema_hash=rebased_schema.get_hash_full(), user_id=USER_ID
        )
        stored = await Branch.get_by_name(db=db, name=branch.name)
        assert (stored.status, stored.branched_from) == (BranchStatus.OPEN, moved.rebase_at.to_string())
        assert stored.active_schema_hash.main == await read_hash_of_schema_in_database(db=db, branch_name=branch.name)
        widget_schema = rebased_schema.get_node(name=WIDGET_KIND, duplicate=False)
        assert sorted(widget_schema.attribute_names) == ["name", "number", "shade", "size"]
        assert widget_schema.human_friendly_id == ["name__value", "shade__value"]

        widgets = {
            widget.get_attribute(name="name").value: widget
            for widget in await NodeManager.query(db=db, schema=WIDGET_KIND, branch=branch)
        }
        assert {name: widget.id for name, widget in widgets.items()} == changed.widget_ids
        assert {
            name: (widget.get_attribute(name="shade").value, widget.get_attribute(name="size").value)
            for name, widget in widgets.items()
        } == {"first": ("blue", 3), "of-the-branch": ("red", 3), "of-the-default-branch": ("green", 3)}
        assert sorted(widget.get_attribute(name="number").value for widget in widgets.values()) == [10, 11, 12]
        await verify_graph(db=db)
