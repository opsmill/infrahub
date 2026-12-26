"""The rebase of a branch that changed the schema as the default branch did, run by its orchestrator."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, override

import pytest

from infrahub.branch.status_checker import BranchStatusChecker
from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.constants import SYSTEM_USER_ID, InfrahubKind
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.merge.schema_step_applier import MergeSchemaStepApplier, StepsCompletion, StepsFinalCheck
from infrahub.core.merge.write_blocker import MergeWriteBlocker
from infrahub.core.node import Node
from infrahub.core.node.resource_manager.number_pool import CoreNumberPool
from infrahub.core.rebase.errors import RebaseRolledBackError
from infrahub.core.rebase.state_store import RebaseBranchStateStore
from infrahub.core.rebase.stopped_rebase_ender import StoppedRebaseOutcome
from infrahub.core.registry import registry
from infrahub.core.schema import SchemaRoot
from infrahub.core.schema_change.enums import SchemaChangeApplicationStatus, SchemaChangeStepStatus
from infrahub.core.schema_change.factory import build_rebase_application_repository
from infrahub.core.timestamp import Timestamp
from infrahub.database.validation import verify_graph
from infrahub.exceptions import MergeFinalCheckFailedError, MergeSchemaChangesRefusedError, RebaseNotEndedError
from tests.component.core.rebase.helpers import (
    USER_ID,
    DelegatingGraphRebaser,
    EnderOfAStoppedWorker,
    build_context,
    build_ender,
    build_orchestrator,
    build_orchestrator_whose_removal_stops,
    read_hash_of_schema_in_database,
    replace_collaborators,
)
from tests.helpers.branch_edges import has_end_time, holds_previous_start_time, read_edges
from tests.helpers.branch_state import read_branch_state
from tests.helpers.schema_load import kind_definition, load_schema_on_branch, renamed_attribute, schema_file

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from infrahub.core.merge.schema_gate import MergeSchemaGateResult
    from infrahub.core.models import SchemaBranchHash
    from infrahub.core.rebase.orchestrator import RebaseOrchestrator
    from infrahub.core.rebase.protocols import StepApplierBuilder
    from infrahub.core.schema_change.merge_application_repository import MergeApplicationRecord
    from infrahub.database import InfrahubDatabase
    from tests.adapters.cache import MemoryCache
    from tests.adapters.workflow import WorkflowRecorder

WIDGET_KIND = "TestingWidget"
NAME = {"name": "name", "kind": "Text"}
COLOR = {"name": "color", "kind": "Text", "optional": True}
SIZE = {"name": "size", "kind": "Number", "optional": True, "default_value": 3}
NUMBER = {
    "name": "number",
    "kind": "NumberPool",
    "optional": False,
    "read_only": True,
    "parameters": {"start_range": 10, "end_range": 99},
}

ROLLED_BACK_BRANCH = "rolled-back-then-rebased"
APPLIED_BRANCH = "applied-then-stopped"
FAILED_COMPLETION_BRANCH = "fails-after-the-completion"
FAILED_DELETION_BRANCH = "fails-in-the-deletion"
FAILED_REMOVAL_BRANCH = "fails-in-the-removal"
FAILED_OPENING_BRANCH = "fails-after-the-opening"
BRANCH_NAMES = (
    ROLLED_BACK_BRANCH,
    APPLIED_BRANCH,
    FAILED_COMPLETION_BRANCH,
    FAILED_DELETION_BRANCH,
    FAILED_REMOVAL_BRANCH,
    FAILED_OPENING_BRANCH,
)

RENAMES_OF_THE_DEFAULT_BRANCH = {WIDGET_KIND: {"color": "shade"}, f"Profile{WIDGET_KIND}": {"color": "shade"}}
ROLLED_BACK_TEXT = "The rebase was rolled back and the branch is unchanged. Rebase the branch again."


@dataclass(frozen=True)
class ChangedBranch:
    """A branch and a default branch that each applied one schema change and created a widget after the branch was created."""

    name: str
    widget_ids: dict[str, str]
    """The ID of each widget, by its name."""


class RebaseFailedError(Exception):
    """The error of a part of a rebase that did its work before it raised."""


class FailingFinalCheck(StepsFinalCheck):
    """A final check that always finds a widget schema that is not the planned one."""

    @override
    async def check(
        self, *, application_id: str, gate_result: MergeSchemaGateResult, step_timestamps: Sequence[Timestamp]
    ) -> None:
        raise MergeFinalCheckFailedError(outcomes=(), differing_kinds=[WIDGET_KIND], step_timestamps=step_timestamps)


class FailingCompletion(StepsCompletion):
    """A completion that raises once the completion that is given has committed."""

    def __init__(self, completion: StepsCompletion) -> None:
        self.completion = completion

    @override
    async def complete(
        self,
        *,
        application_id: str,
        gate_result: MergeSchemaGateResult,
        step_timestamps: Sequence[Timestamp],
        user_id: str,
    ) -> None:
        await self.completion.complete(
            application_id=application_id, gate_result=gate_result, step_timestamps=step_timestamps, user_id=user_id
        )
        raise RebaseFailedError("The connection dropped after the completion was committed")


class FailingDeletionGraphRebaser(DelegatingGraphRebaser):
    @override
    async def delete_closed_edges(self, *, branch: Branch, at: Timestamp) -> int:
        raise RebaseFailedError("The deletion of the closed edges failed")


class FailingRemovalGraphRebaser(DelegatingGraphRebaser):
    @override
    async def remove_start_times(self, *, branch: Branch) -> int:
        raise RebaseFailedError("The removal of the start times failed")


class FailingOpeningStateStore(RebaseBranchStateStore):
    """A state store that raises once the branch is stored as open."""

    @override
    async def open(self, *, branch: Branch, schema_hash: SchemaBranchHash, user_id: str) -> None:
        await super().open(branch=branch, schema_hash=schema_hash, user_id=user_id)
        raise RebaseFailedError("The connection dropped after the branch was opened")


def fail_after_the_completion(orchestrator: RebaseOrchestrator, db: InfrahubDatabase) -> RebaseOrchestrator:
    return replace_collaborators(
        orchestrator,
        build_step_applier=_replace_in_step_applier(orchestrator.build_step_applier, completion=FailingCompletion),
    )


def fail_in_the_deletion(orchestrator: RebaseOrchestrator, db: InfrahubDatabase) -> RebaseOrchestrator:
    return replace_collaborators(
        orchestrator, graph_rebaser=FailingDeletionGraphRebaser(db=db, graph_rebaser=orchestrator.graph_rebaser)
    )


def fail_in_the_removal(orchestrator: RebaseOrchestrator, db: InfrahubDatabase) -> RebaseOrchestrator:
    return replace_collaborators(
        orchestrator, graph_rebaser=FailingRemovalGraphRebaser(db=db, graph_rebaser=orchestrator.graph_rebaser)
    )


def fail_after_the_opening(orchestrator: RebaseOrchestrator, db: InfrahubDatabase) -> RebaseOrchestrator:
    return replace_collaborators(orchestrator, state_store=FailingOpeningStateStore(db=db, branch_registry=registry))


def _replace_in_step_applier(
    build_step_applier: StepApplierBuilder,
    *,
    final_check: StepsFinalCheck | None = None,
    completion: Callable[[StepsCompletion], StepsCompletion] | None = None,
) -> StepApplierBuilder:
    """Return a builder of the same step applier, with another final check, or with a completion built from its own."""

    def build(*, branched_from: Timestamp) -> MergeSchemaStepApplier:
        applier = build_step_applier(branched_from=branched_from)
        assert isinstance(applier, MergeSchemaStepApplier)
        return MergeSchemaStepApplier(
            step_runner=applier.step_runner,
            scope_resolver=applier.scope_resolver,
            records=applier.records,
            metadata_store=applier.metadata_store,
            final_check=final_check or applier.final_check,
            completion=completion(applier.completion) if completion else applier.completion,
            schema_manager=applier.schema_manager,
            branches=applier.branches,
            clock=applier.clock,
        )

    return build


@dataclass(frozen=True)
class FailureOfAnAppliedRebaseCase:
    name: str
    branch_name: str
    fail: Callable[[RebaseOrchestrator, InfrahubDatabase], RebaseOrchestrator]
    """Return the orchestrator with one part that raises once the application of the rebase is applied."""


FAILURE_OF_AN_APPLIED_REBASE_CASES = [
    FailureOfAnAppliedRebaseCase(
        name="after_the_completion_was_committed",
        branch_name=FAILED_COMPLETION_BRANCH,
        fail=fail_after_the_completion,
    ),
    FailureOfAnAppliedRebaseCase(
        name="deletion_of_the_closed_edges", branch_name=FAILED_DELETION_BRANCH, fail=fail_in_the_deletion
    ),
    FailureOfAnAppliedRebaseCase(
        name="removal_of_the_start_times", branch_name=FAILED_REMOVAL_BRANCH, fail=fail_in_the_removal
    ),
    FailureOfAnAppliedRebaseCase(
        name="after_the_branch_was_opened", branch_name=FAILED_OPENING_BRANCH, fail=fail_after_the_opening
    ),
]


async def _create_widget(db: InfrahubDatabase, branch: Branch, name: str, color: str) -> str:
    widget = await Node.init(db=db, schema=WIDGET_KIND, branch=branch)
    await widget.new(db=db, name=name, color=color)
    await widget.save(db=db)
    return widget.id


def _widget_schema(*attributes: dict[str, Any], **properties: Any) -> SchemaRoot:
    return SchemaRoot(**schema_file(kind_definition("Widget", attributes=attributes, **properties)))


async def _read_application(db: InfrahubDatabase, branch_name: str) -> MergeApplicationRecord:
    application = await build_rebase_application_repository(db=db).get_latest_merge_application(branch=branch_name)
    assert application is not None
    return application


async def _assert_write_is_accepted(db: InfrahubDatabase, cache: MemoryCache, branch_name: str) -> None:
    """Run the check that precedes each write on a branch, which raises when the branch does not accept a write."""
    checker = BranchStatusChecker(db=db, merge_write_blocker=MergeWriteBlocker(cache=cache))
    await checker.check(branch=await Branch.get_by_name(db=db, name=branch_name))


async def _assert_branch_is_rebased(
    db: InfrahubDatabase, changed: ChangedBranch, schema_changed_at_before: str | None
) -> None:
    """Assert that the branch is open, that its application is applied, and that each widget has the fields of both schema changes."""
    stored = await Branch.get_by_name(db=db, name=changed.name)
    application = await _read_application(db=db, branch_name=changed.name)
    assert application.application.status is SchemaChangeApplicationStatus.APPLIED
    assert [step.status for step in application.steps] == [SchemaChangeStepStatus.APPLIED] * 2
    assert (stored.status, stored.rebase_started_at, stored.branched_from) == (
        BranchStatus.OPEN,
        None,
        application.application.at,
    )
    schema_hash = await read_hash_of_schema_in_database(db=db, branch_name=changed.name)
    assert stored.active_schema_hash.main == schema_hash
    schema = registry.schema.get_schema_branch(name=changed.name)
    assert schema.get_hash() == schema_hash
    assert schema_changed_at_before is not None
    assert Timestamp(stored.schema_changed_at) > max(
        Timestamp(schema_changed_at_before), Timestamp(application.application.at)
    )
    widget_schema = schema.get_node(name=WIDGET_KIND, duplicate=False)
    assert sorted(widget_schema.attribute_names) == ["name", "number", "shade", "size"]
    assert widget_schema.human_friendly_id == ["name__value", "shade__value"]

    edges = await read_edges(db=db, branch_name=changed.name)
    assert [edge for edge in edges.values() if holds_previous_start_time(edge)] == []
    assert [
        edge for edge in edges.values() if has_end_time(edge) and edge.properties["to"] < application.application.at
    ] == []
    widgets = {
        widget.get_attribute(name="name").value: widget
        for widget in await NodeManager.query(db=db, schema=WIDGET_KIND, branch=stored)
    }
    assert {name: widget.id for name, widget in widgets.items()} == changed.widget_ids
    assert {
        name: (widget.get_attribute(name="shade").value, widget.get_attribute(name="size").value)
        for name, widget in widgets.items()
    } == {"first": ("blue", 3), "of-the-branch": ("red", 3), "of-the-default-branch": ("green", 3)}
    numbers = {widget.get_attribute(name="number").value for widget in widgets.values()}
    assert len(numbers - {None}) == len(widgets)
    await verify_graph(db=db)


class TestStepsOfARebase:
    """The tests share one database. The tests of the branch `ROLLED_BACK_BRANCH` run in order: only the last one leaves it rebased.

    The last test of the class adds a schema change to the default branch.
    """

    @pytest.fixture(scope="class")
    async def changed_branches(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, register_core_schema_db_scope_class: None
    ) -> dict[str, ChangedBranch]:
        """Give the default branch and each branch a schema change whose migrations write to the nodes that the other one created."""
        registry.node[InfrahubKind.NUMBERPOOL] = CoreNumberPool
        main = default_branch_scope_class
        await load_schema_on_branch(db=db, branch=main, schema=_widget_schema(NAME, COLOR))
        first_id = await _create_widget(db=db, branch=main, name="first", color="blue")
        branches = [await create_branch(db=db, branch_name=name) for name in BRANCH_NAMES]
        id_of_the_default_branch = await _create_widget(db=db, branch=main, name="of-the-default-branch", color="green")
        changed_branches: dict[str, ChangedBranch] = {}
        for branch in branches:
            id_of_the_branch = await _create_widget(db=db, branch=branch, name="of-the-branch", color="red")
            await load_schema_on_branch(
                db=db, branch=branch, schema=_widget_schema(SIZE, human_friendly_id=["name__value", "color__value"])
            )
            changed_branches[branch.name] = ChangedBranch(
                name=branch.name,
                widget_ids={
                    "first": first_id,
                    "of-the-branch": id_of_the_branch,
                    "of-the-default-branch": id_of_the_default_branch,
                },
            )
        shade = renamed_attribute(branch=main, kind=WIDGET_KIND, attribute=COLOR, new_name="shade")
        await load_schema_on_branch(db=db, branch=main, schema=_widget_schema(shade, NUMBER))
        return changed_branches

    async def test_rebase_whose_final_check_fails_raises_that_it_was_rolled_back_and_leaves_the_branch_as_before(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        changed_branches: dict[str, ChangedBranch],
        memory_cache: MemoryCache,
        workflow_recorder: WorkflowRecorder,
    ) -> None:
        before = await read_branch_state(db=db, branch_name=ROLLED_BACK_BRANCH)
        assert before.schema_hash is not None
        branch = await Branch.get_by_name(db=db, name=ROLLED_BACK_BRANCH)
        orchestrator = await build_orchestrator(
            db=db, default_branch=default_branch_scope_class, branch=branch, cache=memory_cache
        )
        failing_orchestrator = replace_collaborators(
            orchestrator,
            build_step_applier=_replace_in_step_applier(
                orchestrator.build_step_applier, final_check=FailingFinalCheck()
            ),
        )

        expected_text = (
            f"Failed to rebase branch '{ROLLED_BACK_BRANCH}': the final check failed. The stored schema differs from "
            f"the planned schema for: '{WIDGET_KIND}'. {ROLLED_BACK_TEXT}"
        )
        with pytest.raises(RebaseRolledBackError, match=f"^{re.escape(expected_text)}$") as exc_info:
            await failing_orchestrator.rebase(
                context=build_context(default_branch=default_branch_scope_class), user_id=USER_ID
            )

        final_check_error = exc_info.value.__cause__
        assert isinstance(final_check_error, MergeFinalCheckFailedError)
        assert len(final_check_error.step_timestamps) == 2
        assert await read_branch_state(db=db, branch_name=ROLLED_BACK_BRANCH) == before
        assert await read_hash_of_schema_in_database(db=db, branch_name=ROLLED_BACK_BRANCH) == before.schema_hash.main
        assert registry.schema.get_schema_branch(name=ROLLED_BACK_BRANCH).get_hash() == before.schema_hash.main
        assert (branch.active_schema_hash, branch.schema_changed_at, branch.branched_from) == (
            before.schema_hash,
            before.schema_changed_at,
            before.branched_from,
        )
        application = (await _read_application(db=db, branch_name=ROLLED_BACK_BRANCH)).application
        assert (application.status, application.error) == (
            SchemaChangeApplicationStatus.ROLLED_BACK,
            expected_text,
        )
        await _assert_write_is_accepted(db=db, cache=memory_cache, branch_name=branch.name)
        await verify_graph(db=db)

    @pytest.mark.parametrize(
        "status",
        [
            pytest.param(SchemaChangeApplicationStatus.RUNNING, id="running"),
            pytest.param(SchemaChangeApplicationStatus.FAILED, id="failed"),
        ],
    )
    async def test_end_rolls_back_a_rebase_that_stopped_after_its_steps_and_before_its_completion(
        self,
        status: SchemaChangeApplicationStatus,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        changed_branches: dict[str, ChangedBranch],
        memory_cache: MemoryCache,
        workflow_recorder: WorkflowRecorder,
    ) -> None:
        before = await read_branch_state(db=db, branch_name=ROLLED_BACK_BRANCH)
        assert before.schema_hash is not None
        orchestrator = await build_orchestrator(
            db=db,
            default_branch=default_branch_scope_class,
            branch=await Branch.get_by_name(db=db, name=ROLLED_BACK_BRANCH),
            cache=memory_cache,
        )
        stopping_orchestrator = replace_collaborators(
            orchestrator,
            stopped_rebase_ender=EnderOfAStoppedWorker(ender=orchestrator.stopped_rebase_ender),
            build_step_applier=_replace_in_step_applier(
                orchestrator.build_step_applier, final_check=FailingFinalCheck()
            ),
        )
        with pytest.raises(RebaseNotEndedError, match=WIDGET_KIND):
            await stopping_orchestrator.rebase(
                context=build_context(default_branch=default_branch_scope_class), user_id=USER_ID
            )
        stopped = await Branch.get_by_name(db=db, name=ROLLED_BACK_BRANCH)
        assert stopped.status is BranchStatus.NEED_REBASE
        assert stopped.branched_from != before.branched_from
        assert (stopped.schema_hash, stopped.schema_changed_at) == (before.schema_hash, before.schema_changed_at)
        assert await read_hash_of_schema_in_database(db=db, branch_name=ROLLED_BACK_BRANCH) != before.schema_hash.main
        application = (await _read_application(db=db, branch_name=ROLLED_BACK_BRANCH)).application
        assert application.status is SchemaChangeApplicationStatus.RUNNING
        if status is SchemaChangeApplicationStatus.FAILED:
            await build_rebase_application_repository(db=db).close_merge_application(
                application_id=application.uuid, status=status, error="The rollback failed.", user_id=SYSTEM_USER_ID
            )

        outcome = await build_ender(db=db).end(branch=stopped, user_id=USER_ID)

        assert outcome is StoppedRebaseOutcome.ROLLED_BACK
        assert await read_branch_state(db=db, branch_name=ROLLED_BACK_BRANCH) == before
        assert await read_hash_of_schema_in_database(db=db, branch_name=ROLLED_BACK_BRANCH) == before.schema_hash.main
        assert registry.schema.get_schema_branch(name=ROLLED_BACK_BRANCH).get_hash() == before.schema_hash.main
        application = (await _read_application(db=db, branch_name=ROLLED_BACK_BRANCH)).application
        assert (application.status, application.error) == (
            SchemaChangeApplicationStatus.ROLLED_BACK,
            f"The rebase stopped before it ended. {ROLLED_BACK_TEXT}",
        )
        await _assert_write_is_accepted(db=db, cache=memory_cache, branch_name=stopped.name)
        await verify_graph(db=db)

    async def test_rebase_migrates_the_nodes_of_both_sides_and_replaces_the_application_of_the_earlier_rebase(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        changed_branches: dict[str, ChangedBranch],
        memory_cache: MemoryCache,
        workflow_recorder: WorkflowRecorder,
    ) -> None:
        before = await read_branch_state(db=db, branch_name=ROLLED_BACK_BRANCH)
        earlier_application = await _read_application(db=db, branch_name=ROLLED_BACK_BRANCH)
        orchestrator = await build_orchestrator(
            db=db,
            default_branch=default_branch_scope_class,
            branch=await Branch.get_by_name(db=db, name=ROLLED_BACK_BRANCH),
            cache=memory_cache,
        )

        result = await orchestrator.rebase(
            context=build_context(default_branch=default_branch_scope_class), user_id=USER_ID
        )

        application = await _read_application(db=db, branch_name=ROLLED_BACK_BRANCH)
        assert application.application.uuid == result.application_id
        assert (
            await build_rebase_application_repository(db=db).get_merge_application(
                branch=ROLLED_BACK_BRANCH, merge_at=Timestamp(earlier_application.application.at)
            )
            is None
        )
        assert result.attributes_renamed_by_branch == {}
        assert result.attributes_renamed_by_default_branch == RENAMES_OF_THE_DEFAULT_BRANCH
        await _assert_branch_is_rebased(
            db=db, changed=changed_branches[ROLLED_BACK_BRANCH], schema_changed_at_before=before.schema_changed_at
        )

    async def test_end_finishes_a_rebase_that_stopped_after_its_application_was_applied(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        changed_branches: dict[str, ChangedBranch],
        memory_cache: MemoryCache,
        workflow_recorder: WorkflowRecorder,
    ) -> None:
        """The process that ends the rebase holds the schema that the branch had before the rebase."""
        before = await read_branch_state(db=db, branch_name=APPLIED_BRANCH)
        assert before.schema_hash is not None
        schema_before = registry.schema.get_schema_branch(name=APPLIED_BRANCH).duplicate_with_own_cache(
            name=APPLIED_BRANCH
        )
        orchestrator = await build_orchestrator_whose_removal_stops(
            db=db,
            default_branch=default_branch_scope_class,
            branch=await Branch.get_by_name(db=db, name=APPLIED_BRANCH),
            cache=memory_cache,
        )
        with pytest.raises(RebaseNotEndedError, match=APPLIED_BRANCH):
            await orchestrator.rebase(context=build_context(default_branch=default_branch_scope_class), user_id=USER_ID)
        registry.schema.set_schema_branch(name=APPLIED_BRANCH, schema=schema_before)
        stopped = await Branch.get_by_name(db=db, name=APPLIED_BRANCH)
        assert (stopped.status, stopped.schema_hash) == (BranchStatus.NEED_REBASE, before.schema_hash)

        outcome = await build_ender(db=db).end(branch=stopped, user_id=USER_ID)

        assert outcome is StoppedRebaseOutcome.FINISHED
        await _assert_branch_is_rebased(
            db=db, changed=changed_branches[APPLIED_BRANCH], schema_changed_at_before=before.schema_changed_at
        )

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in FAILURE_OF_AN_APPLIED_REBASE_CASES])
    async def test_rebase_that_fails_once_its_application_is_applied_is_finished_and_returns_its_result(
        self,
        case: FailureOfAnAppliedRebaseCase,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        changed_branches: dict[str, ChangedBranch],
        memory_cache: MemoryCache,
        workflow_recorder: WorkflowRecorder,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        before = await read_branch_state(db=db, branch_name=case.branch_name)
        orchestrator = await build_orchestrator(
            db=db,
            default_branch=default_branch_scope_class,
            branch=await Branch.get_by_name(db=db, name=case.branch_name),
            cache=memory_cache,
        )

        result = await case.fail(orchestrator, db).rebase(
            context=build_context(default_branch=default_branch_scope_class), user_id=USER_ID
        )

        assert (
            f"The rebase of branch '{case.branch_name}' raised an error once the branch was rebased. The rebase was "
            "ended again without an error, so the work that follows a rebase runs"
        ) in caplog.messages
        assert result.attributes_renamed_by_branch == {}
        assert result.attributes_renamed_by_default_branch == RENAMES_OF_THE_DEFAULT_BRANCH
        await _assert_branch_is_rebased(
            db=db, changed=changed_branches[case.branch_name], schema_changed_at_before=before.schema_changed_at
        )

    async def test_rebase_refused_for_an_attribute_that_both_branches_added_leaves_the_branch_as_before(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        changed_branches: dict[str, ChangedBranch],
        memory_cache: MemoryCache,
        workflow_recorder: WorkflowRecorder,
    ) -> None:
        branch = await create_branch(db=db, branch_name="refused")
        for changed_branch, label in ((branch, "Weight"), (default_branch_scope_class, "Weight in kg")):
            await load_schema_on_branch(
                db=db,
                branch=changed_branch,
                schema=_widget_schema({"name": "weight", "kind": "Number", "optional": True, "label": label}),
            )
        before = await read_branch_state(db=db, branch_name=branch.name)
        orchestrator = await build_orchestrator(
            db=db, default_branch=default_branch_scope_class, branch=branch, cache=memory_cache
        )

        with pytest.raises(
            MergeSchemaChangesRefusedError, match=re.escape("Both branches added the attribute 'weight'")
        ) as exc_info:
            await orchestrator.rebase(context=build_context(default_branch=default_branch_scope_class), user_id=USER_ID)

        assert await read_branch_state(db=db, branch_name=branch.name) == before
        application = (await _read_application(db=db, branch_name=branch.name)).application
        assert (application.status, application.error) == (
            SchemaChangeApplicationStatus.REFUSED,
            exc_info.value.message,
        )
        await _assert_write_is_accepted(db=db, cache=memory_cache, branch_name=branch.name)
        await verify_graph(db=db)
