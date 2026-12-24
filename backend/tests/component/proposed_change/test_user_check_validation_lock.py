from __future__ import annotations

import asyncio
import uuid
from typing import TYPE_CHECKING, Any

import anyio
import pytest

from infrahub import lock
from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.checks.models import CheckDefinitionModel
from infrahub.context import BranchContext, InfrahubContext
from infrahub.core.constants import InfrahubKind, ValidatorConclusion, ValidatorState
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.protocols import CoreUserValidator
from infrahub.message_bus.types import ProposedChangeBranchDiff
from infrahub.proposed_change.branch_diff import set_diff_summary_cache
from infrahub.proposed_change.models import RequestUserCheckDefinitionCheck
from infrahub.proposed_change.tasks import validate_user_check_definition
from infrahub.proposed_change.user_checks import USER_CHECK_VALIDATION_LOCK_NAMESPACE
from infrahub.workflows.catalogue import GIT_REPOSITORY_USER_CHECK_RUN
from tests.adapters.lock import LockAction, LockTimeline, install_recording_lock_registry
from tests.adapters.workflow import WorkflowRecorder
from tests.component.checks._base import TAG_NAMES, CheckInstanceStoreTestBase
from tests.helpers.workflow_override import override_workflow

from .test_artifact_retry_concurrency import NotifyingLockTimeline

if TYPE_CHECKING:
    from collections.abc import Generator

    from fast_depends import Provider

    from infrahub.context import InfrahubContext as Context
    from infrahub.core.branch import Branch
    from infrahub.core.protocols import CoreAccount
    from infrahub.database import InfrahubDatabase
    from infrahub.events.models import EventContext
    from infrahub.workflows.constants import WorkflowPriority
    from infrahub.workflows.models import WorkflowDefinition
    from tests.adapters.cache import MemoryCache

WAIT_TIMEOUT_SECONDS = 30
FIRST_MEMBER_FINISHED = "first member finished"
SOURCE_BRANCH = "user-check-lock"
TAG_QUERY = "query TagNames { TestingTag { edges { node { name { value } } } } }"


class BlockedUserCheckWorkflow(WorkflowRecorder):
    """Fail every member check of the first run, holding its first member until the test releases it."""

    def __init__(self, first_run_member_count: int, timeline: LockTimeline) -> None:
        super().__init__()
        self.first_run_member_count = first_run_member_count
        self.timeline = timeline
        self.first_run_started = asyncio.Event()
        self.release_first_member = asyncio.Event()
        self.first_member_cancelled = False

    async def execute_workflow(
        self,
        workflow: WorkflowDefinition,
        expected_return: type | None = None,
        context: Context | EventContext | None = None,
        parameters: dict[str, Any] | None = None,
        tags: list[str] | None = None,
        priority: WorkflowPriority | None = None,
    ) -> Any:
        result = await super().execute_workflow(
            workflow=workflow,
            expected_return=expected_return,
            context=context,
            parameters=parameters,
            tags=tags,
            priority=priority,
        )
        if workflow != GIT_REPOSITORY_USER_CHECK_RUN:
            return result
        call_number = len(self.get_execute_calls_for(GIT_REPOSITORY_USER_CHECK_RUN))
        if call_number == self.first_run_member_count:
            self.first_run_started.set()
        if call_number == 1:
            try:
                await asyncio.wait_for(self.release_first_member.wait(), timeout=WAIT_TIMEOUT_SECONDS)
            except asyncio.CancelledError:
                self.first_member_cancelled = True
                raise
            self.timeline.checkpoint(FIRST_MEMBER_FINISHED)
        if call_number <= self.first_run_member_count:
            return ValidatorConclusion.FAILURE
        return ValidatorConclusion.SUCCESS


@pytest.fixture
def lock_timeline() -> Generator[NotifyingLockTimeline]:
    original = lock.registry
    timeline = NotifyingLockTimeline()
    install_recording_lock_registry(timeline=timeline)
    try:
        yield timeline
    finally:
        lock.registry = original


class TestUserCheckValidationLock(CheckInstanceStoreTestBase):
    @pytest.fixture(scope="class")
    async def lock_dataset(
        self, db: InfrahubDatabase, default_branch: Branch, dataset: dict[str, Any]
    ) -> dict[str, Any]:
        """A check definition targeted at every tag and a proposed change from a branch."""
        query = await Node.init(db=db, schema=InfrahubKind.GRAPHQLQUERY)
        await query.new(db=db, name="lock-tag-names", query=TAG_QUERY)
        await query.save(db=db)
        group = await Node.init(db=db, schema=InfrahubKind.STANDARDGROUP)
        await group.new(db=db, name="lock-targets", members=list(dataset["tags"].values()))
        await group.save(db=db)
        definition = await Node.init(db=db, schema=InfrahubKind.CHECKDEFINITION)
        await definition.new(
            db=db,
            name="lock-check",
            file_path="checks/check.py",
            class_name="Check",
            repository=dataset["repository"],
            query=query,
            targets=group,
        )
        await definition.save(db=db)
        await create_branch(db=db, branch_name=SOURCE_BRANCH)
        proposed_change = await Node.init(db=db, schema=InfrahubKind.PROPOSEDCHANGE)
        await proposed_change.new(
            db=db, name="lock", source_branch=SOURCE_BRANCH, destination_branch=default_branch.name
        )
        await proposed_change.save(db=db)
        return {
            "proposed_change_id": proposed_change.id,
            "definition": CheckDefinitionModel(
                definition_id=definition.id,
                definition_name="lock-check",
                query_id=query.id,
                query_name="lock-tag-names",
                query_payload=TAG_QUERY,
                repository_id=dataset["repository"].id,
                group_id=group.id,
                file_path="checks/check.py",
                class_name="Check",
                timeout=10,
            ),
        }

    async def test_cancelled_run_holds_the_lock_until_its_member_checks_stop(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        admin_account: CoreAccount,
        memory_cache: MemoryCache,
        dependency_provider: Provider,
        lock_dataset: dict[str, Any],
        lock_timeline: NotifyingLockTimeline,
    ) -> None:
        pipeline_id = uuid.uuid4()
        await set_diff_summary_cache(pipeline_id=pipeline_id, diff_summary=[], cache=memory_cache)
        definition: CheckDefinitionModel = lock_dataset["definition"]
        model = RequestUserCheckDefinitionCheck(
            proposed_change=lock_dataset["proposed_change_id"],
            source_branch=SOURCE_BRANCH,
            source_branch_sync_with_git=False,
            destination_branch=default_branch.name,
            branch_diff=ProposedChangeBranchDiff(pipeline_id=pipeline_id),
            check_definition=definition,
            selection_reasons=[],
        )
        context = InfrahubContext(
            branch=BranchContext(name=default_branch.name),
            account=AccountSession(account_id=admin_account.id, auth_type=AuthType.API),
        )
        member_count = len(TAG_NAMES)
        workflow = BlockedUserCheckWorkflow(first_run_member_count=member_count, timeline=lock_timeline)
        lock_name = lock.registry.get(
            name=f"{lock_dataset['proposed_change_id']}:{definition.definition_id}",
            namespace=USER_CHECK_VALIDATION_LOCK_NAMESPACE,
        ).name

        def lock_actions() -> list[LockAction]:
            return [event.action for event in lock_timeline.events if event.name == lock_name]

        # A cancelled anyio scope cancels its task again on every loop pass, as the worker's task group does.
        first_scope = anyio.CancelScope()

        async def run_first() -> None:
            with first_scope:
                await validate_user_check_definition(model=model, context=context)

        with override_workflow(workflow=workflow, dependency_provider=dependency_provider):
            first = asyncio.create_task(run_first())
            second: asyncio.Task[None] | None = None
            try:
                await asyncio.wait_for(workflow.first_run_started.wait(), timeout=WAIT_TIMEOUT_SECONDS)
                first_scope.cancel()
                second = asyncio.create_task(validate_user_check_definition(model=model, context=context))
                await lock_timeline.wait_until(lambda: lock_timeline.waiting(lock_name) == 1)

                assert not first.done()
                assert lock_actions() == [LockAction.WAIT, LockAction.ACQUIRE, LockAction.WAIT]
                assert not workflow.first_member_cancelled
                assert len(workflow.get_execute_calls_for(GIT_REPOSITORY_USER_CHECK_RUN)) == member_count

                workflow.release_first_member.set()
                await asyncio.wait_for(first, timeout=WAIT_TIMEOUT_SECONDS)
                assert first_scope.cancelled_caught
                await asyncio.wait_for(second, timeout=WAIT_TIMEOUT_SECONDS)
            finally:
                workflow.release_first_member.set()
                running = [task for task in (first, second) if task is not None]
                for task in running:
                    if not task.done():
                        task.cancel()
                await asyncio.wait_for(asyncio.gather(*running, return_exceptions=True), timeout=WAIT_TIMEOUT_SECONDS)

        assert lock_actions() == [
            LockAction.WAIT,
            LockAction.ACQUIRE,
            LockAction.WAIT,
            LockAction.RELEASE,
            LockAction.ACQUIRE,
            LockAction.RELEASE,
        ]
        second_acquired = [
            event.seq
            for event in lock_timeline.events
            if event.name == lock_name and event.action == LockAction.ACQUIRE
        ][1]
        assert lock_timeline.checkpoint_seqs(FIRST_MEMBER_FINISHED)[0] < second_acquired
        assert not workflow.first_member_cancelled
        runs = [call["parameters"]["model"] for call in workflow.get_execute_calls_for(GIT_REPOSITORY_USER_CHECK_RUN)]
        assert sorted(run.name for run in runs) == sorted([*TAG_NAMES, *TAG_NAMES])
        validators = await NodeManager.query(
            db=db,
            schema=CoreUserValidator,
            filters={"proposed_change__ids": [lock_dataset["proposed_change_id"]]},
        )
        assert len(validators) == 1
        assert validators[0].state.value.value == ValidatorState.COMPLETED.value
        assert validators[0].conclusion.value.value == ValidatorConclusion.SUCCESS.value
