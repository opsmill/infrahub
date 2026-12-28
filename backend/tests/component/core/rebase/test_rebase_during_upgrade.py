from __future__ import annotations

import re
from typing import TYPE_CHECKING

import pytest
import typer
from prefect.context import FlowRunContext

from infrahub.cli.db import trigger_rebase_branches
from infrahub.core.branch import Branch
from infrahub.core.branch.data_deleter import BranchDataDeleter
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.branch.tasks import rebase_branch_during_upgrade
from infrahub.core.graph import GRAPH_VERSION
from infrahub.core.initialization import create_branch
from infrahub.core.rebase.constants import BRANCH_REBASE_LOCK_NAMESPACE
from infrahub.core.rebase.factory import build_rebase_gate
from infrahub.core.schema import SchemaRoot
from infrahub.core.schema_change.constants import SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE
from infrahub.core.schema_change.enums import SchemaChangeApplicationStatus
from infrahub.core.schema_change.factory import build_rebase_application_repository, build_schema_change_repository
from infrahub.core.schema_change.staging.apply_state import StagedApplyState
from infrahub.core.timestamp import Timestamp
from infrahub.core.validators.tasks import schema_validate_migrations
from infrahub.database.validation import verify_graph
from infrahub.exceptions import ValidationError
from infrahub.lock import GLOBAL_GRAPH_LOCK, GLOBAL_SCHEMA_LOCK, get_lock_cache_key
from infrahub.services.component import COMPONENT_GIT_AGENT, WorkerHeartbeatReader
from infrahub.worker import WORKER_IDENTITY
from infrahub.workers.dependencies import build_database
from tests.adapters.worker_liveness import StaticWorkerLiveness
from tests.component.core.rebase.helpers import (
    STOPPED_WORKER_ID,
    CarBranch,
    assert_branch_is_rebased,
    build_context,
)
from tests.component.core.schema_change.staging.helpers import leave_stopped_apply_on_branch
from tests.helpers.branch_edges import holds_previous_start_time
from tests.helpers.branch_state import read_branch_state
from tests.helpers.component import build_command_heartbeat
from tests.helpers.dependency_override import override_dependency
from tests.helpers.failing_migration import MigrationFailure, failing_migration
from tests.helpers.grace_period import pinned_grace_period
from tests.helpers.lock import build_lock_token
from tests.helpers.schema_load import load_schema_on_branch, schema_file
from tests.helpers.stopped_rebase_move import (
    NBR_EDGES_OF_THE_FIRST_BATCH,
    stop_rebase_after_the_first_batch_of_its_move,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Generator

    from fast_depends import Provider

    from infrahub.database import InfrahubDatabase
    from tests.adapters.cache import MemoryCache
    from tests.adapters.workflow import WorkflowRecorder

RUNNING_WORKER_ID = "task-worker-that-runs"
HEARTBEAT_KEY_OF_THE_RUNNING_WORKER = f"workers:active:{COMPONENT_GIT_AGENT}:worker:{RUNNING_WORKER_ID}"
OLDER_GRAPH_VERSION = GRAPH_VERSION - 1
SERIAL = {"name": "serial", "kind": "Text", "optional": True}

UPGRADE_REBASE_RESULT = re.compile(r"Rebased branch '([^']+)' \(ID: ([^)]+)\) (\w+)")
"""The branch name, the branch ID and the result of each line that the upgrade prints for a rebase."""

GRACE_PERIOD_THAT_OUTLASTS_A_TEST_SECONDS = 3600


@pytest.fixture
def grace_period_that_outlasts_the_test() -> Generator[None]:
    """Let a rebase that started during the test read as running, whatever holds its lock, to a reader that uses the setting."""
    with pinned_grace_period(seconds=GRACE_PERIOD_THAT_OUTLASTS_A_TEST_SECONDS):
        yield


async def mark_for_upgrade_rebase(db: InfrahubDatabase, branch_name: str) -> Branch:
    """Leave the branch as an upgrade marks a branch whose graph version is older than the graph version of the code."""
    branch = await Branch.get_by_name(db=db, name=branch_name)
    branch.graph_version = OLDER_GRAPH_VERSION
    branch.status = BranchStatus.NEED_UPGRADE_REBASE
    await branch.save(db=db)
    return branch


class ValidationDatabaseError(Exception):
    """The error of a database that the validations of a schema cannot reach."""


class TestRebaseDuringUpgrade:
    """The tests share one database, and each test rebases branches of its own.

    The process has no worker component, as the process of the upgrade command.
    """

    async def test_rebase_of_an_upgrade_ends_a_stopped_rebase_inside_the_grace_period_whose_lock_is_still_held(
        self,
        db: InfrahubDatabase,
        car_branch_factory: Callable[[str], Awaitable[CarBranch]],
        grace_period_that_outlasts_the_test: None,
        dependency_provider: Provider,
        memory_cache: MemoryCache,
        workflow_recorder: WorkflowRecorder,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        branch_name = "stopped-a-moment-ago"
        car_branch = await car_branch_factory(branch_name)
        before = await read_branch_state(db=db, branch_name=branch_name)
        await stop_rebase_after_the_first_batch_of_its_move(db=db, branch=car_branch.branch)
        rebase_lock_key = get_lock_cache_key(name=branch_name, namespace=BRANCH_REBASE_LOCK_NAMESPACE)
        await memory_cache.set(key=rebase_lock_key, value=build_lock_token(STOPPED_WORKER_ID))
        stopped = await mark_for_upgrade_rebase(db=db, branch_name=branch_name)
        assert stopped.rebase_started_at is not None
        gate_of_a_task_worker = build_rebase_gate(
            cache=memory_cache, worker_liveness=StaticWorkerLiveness(active_worker_ids=set())
        )
        assert await gate_of_a_task_worker.read_state(branch=stopped) is StagedApplyState.RUNNING
        capsys.readouterr()

        with override_dependency(build_database, lambda singleton=True: db, dependency_provider=dependency_provider):  # noqa: ARG005
            await trigger_rebase_branches(
                db=db, branches=[stopped], heartbeat=build_command_heartbeat(cache=memory_cache)
            )

        report = " ".join(capsys.readouterr().out.split())
        assert UPGRADE_REBASE_RESULT.findall(report) == [(branch_name, str(stopped.uuid), "SUCCESS")]
        assert await memory_cache.get(key=rebase_lock_key) is None
        await assert_branch_is_rebased(
            db=db, branch_name=branch_name, before=before, later_than=Timestamp(before.branched_from)
        )
        assert (await Branch.get_by_name(db=db, name=branch_name)).graph_version == GRAPH_VERSION

    async def test_upgrade_reports_a_branch_whose_staged_apply_stopped_as_failed_and_rebases_the_next_branch(
        self,
        db: InfrahubDatabase,
        car_branch_factory: Callable[[str], Awaitable[CarBranch]],
        dependency_provider: Provider,
        memory_cache: MemoryCache,
        workflow_recorder: WorkflowRecorder,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        branch_name = "stopped-apply"
        next_branch_name = "after-stopped-apply"
        await car_branch_factory(branch_name)
        await leave_stopped_apply_on_branch(
            db=db, cache=memory_cache, branch_name=branch_name, lock_holder=STOPPED_WORKER_ID
        )
        apply_lock_key = get_lock_cache_key(name=branch_name, namespace=SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE)
        apply_lock_token = memory_cache.storage[apply_lock_key]
        graph_lock_key = get_lock_cache_key(name=GLOBAL_GRAPH_LOCK)
        await memory_cache.set(key=graph_lock_key, value=build_lock_token(STOPPED_WORKER_ID))
        await create_branch(db=db, branch_name=next_branch_name)
        refused = await mark_for_upgrade_rebase(db=db, branch_name=branch_name)
        rebased = await mark_for_upgrade_rebase(db=db, branch_name=next_branch_name)
        before = await read_branch_state(db=db, branch_name=branch_name)
        refused_before = await Branch.get_by_name(db=db, name=branch_name)
        capsys.readouterr()

        with override_dependency(build_database, lambda singleton=True: db, dependency_provider=dependency_provider):  # noqa: ARG005
            await trigger_rebase_branches(
                db=db, branches=[refused, rebased], heartbeat=build_command_heartbeat(cache=memory_cache)
            )

        report = " ".join(capsys.readouterr().out.split())
        assert UPGRADE_REBASE_RESULT.findall(report) == [
            (branch_name, str(refused.uuid), "FAILED"),
            (next_branch_name, str(rebased.uuid), "SUCCESS"),
        ]
        assert await read_branch_state(db=db, branch_name=branch_name) == before
        refused_after = await Branch.get_by_name(db=db, name=branch_name)
        assert refused_after.model_dump() == refused_before.model_dump()
        assert (refused_after.status, refused_after.graph_version, refused_after.rebase_started_at) == (
            BranchStatus.NEED_UPGRADE_REBASE,
            OLDER_GRAPH_VERSION,
            None,
        )
        assert await memory_cache.get(key=apply_lock_key) == apply_lock_token
        assert await memory_cache.get(key=graph_lock_key) is None
        rebased_after = await Branch.get_by_name(db=db, name=next_branch_name)
        assert (rebased_after.status, rebased_after.graph_version) == (BranchStatus.OPEN, GRAPH_VERSION)
        assert Timestamp(rebased_after.get_branched_from()) > Timestamp(rebased.get_branched_from())
        await verify_graph(db=db)

    async def test_upgrade_refuses_a_branch_whose_rebase_an_active_worker_runs_and_rebases_the_next_branch(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        car_branch_factory: Callable[[str], Awaitable[CarBranch]],
        dependency_provider: Provider,
        memory_cache: MemoryCache,
        workflow_recorder: WorkflowRecorder,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """A task worker has a heartbeat."""
        branch_name = "rebase-of-a-worker"
        next_branch_name = "after-rebase-of-a-worker"
        await memory_cache.set(key=HEARTBEAT_KEY_OF_THE_RUNNING_WORKER, value=Timestamp().to_string())
        await car_branch_factory(branch_name)
        await create_branch(db=db, branch_name=next_branch_name)
        await mark_for_upgrade_rebase(db=db, branch_name=branch_name)
        rebased = await mark_for_upgrade_rebase(db=db, branch_name=next_branch_name)
        await stop_rebase_after_the_first_batch_of_its_move(
            db=db, branch=await Branch.get_by_name(db=db, name=branch_name)
        )
        locks_of_the_running_worker = {
            get_lock_cache_key(name=branch_name, namespace=BRANCH_REBASE_LOCK_NAMESPACE): build_lock_token(
                RUNNING_WORKER_ID
            ),
            get_lock_cache_key(name=GLOBAL_GRAPH_LOCK): build_lock_token(RUNNING_WORKER_ID),
            get_lock_cache_key(name=GLOBAL_SCHEMA_LOCK): build_lock_token(RUNNING_WORKER_ID),
        }
        for key, token in locks_of_the_running_worker.items():
            await memory_cache.set(key=key, value=token)
        before = await read_branch_state(db=db, branch_name=branch_name)
        refused = await Branch.get_by_name(db=db, name=branch_name)
        assert (refused.status, refused.status_before_rebase) == (
            BranchStatus.NEED_REBASE,
            BranchStatus.NEED_UPGRADE_REBASE,
        )
        assert refused.rebase_started_at is not None
        assert len([edge for edge in before.edges.values() if holds_previous_start_time(edge)]) == (
            NBR_EDGES_OF_THE_FIRST_BATCH
        )
        capsys.readouterr()

        running_rebase_refusal = (
            f"A rebase of branch '{branch_name}' is running. Wait until the rebase task ends, then retry."
        )
        with override_dependency(build_database, lambda singleton=True: db, dependency_provider=dependency_provider):  # noqa: ARG005
            with pytest.raises(ValidationError, match=f"^{re.escape(running_rebase_refusal)}$"):
                await rebase_branch_during_upgrade(
                    branch=branch_name, context=build_context(default_branch_scope_class)
                )
            await trigger_rebase_branches(
                db=db, branches=[refused, rebased], heartbeat=build_command_heartbeat(cache=memory_cache)
            )

        report = " ".join(capsys.readouterr().out.split())
        assert UPGRADE_REBASE_RESULT.findall(report) == [
            (branch_name, str(refused.uuid), "FAILED"),
            (next_branch_name, str(rebased.uuid), "SUCCESS"),
        ]
        assert await read_branch_state(db=db, branch_name=branch_name) == before
        refused_after = await Branch.get_by_name(db=db, name=branch_name)
        assert refused_after.model_dump() == refused.model_dump()
        assert {
            key: await memory_cache.get(key=key) for key in locks_of_the_running_worker
        } == locks_of_the_running_worker
        # Nothing expires in this cache, so it still holds the heartbeat that the command wrote while it rebased.
        assert await WorkerHeartbeatReader(cache=memory_cache).list_active_worker_ids() == {
            RUNNING_WORKER_ID,
            WORKER_IDENTITY,
        }
        rebased_after = await Branch.get_by_name(db=db, name=next_branch_name)
        assert (rebased_after.status, rebased_after.graph_version) == (BranchStatus.OPEN, GRAPH_VERSION)
        assert Timestamp(rebased_after.get_branched_from()) > Timestamp(rebased.get_branched_from())
        await verify_graph(db=db)

    async def test_upgrade_reports_a_branch_whose_rebase_was_rolled_back_as_failed_and_rebases_the_next_branch(
        self,
        db: InfrahubDatabase,
        car_branch_factory: Callable[[str], Awaitable[CarBranch]],
        dependency_provider: Provider,
        memory_cache: MemoryCache,
        workflow_recorder: WorkflowRecorder,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        branch_name = "migration-that-fails"
        next_branch_name = "after-migration-that-fails"
        branch = (await car_branch_factory(branch_name)).branch
        await load_schema_on_branch(
            db=db,
            branch=branch,
            schema=SchemaRoot(**schema_file({"name": "Car", "namespace": "Test", "attributes": [SERIAL]})),
        )
        await create_branch(db=db, branch_name=next_branch_name)
        rolled_back = await mark_for_upgrade_rebase(db=db, branch_name=branch_name)
        rebased = await mark_for_upgrade_rebase(db=db, branch_name=next_branch_name)
        before = await read_branch_state(db=db, branch_name=branch_name)
        capsys.readouterr()

        with (
            failing_migration(
                failure=MigrationFailure(kind="TestCar", error="The migration failed on purpose", after_writes=True)
            ),
            override_dependency(build_database, lambda singleton=True: db, dependency_provider=dependency_provider),  # noqa: ARG005
        ):
            await trigger_rebase_branches(
                db=db, branches=[rolled_back, rebased], heartbeat=build_command_heartbeat(cache=memory_cache)
            )

        report = " ".join(capsys.readouterr().out.split())
        assert UPGRADE_REBASE_RESULT.findall(report) == [
            (branch_name, str(rolled_back.uuid), "FAILED"),
            (next_branch_name, str(rebased.uuid), "SUCCESS"),
        ]
        assert await read_branch_state(db=db, branch_name=branch_name) == before
        application = await build_rebase_application_repository(db=db).get_latest_merge_application(branch=branch_name)
        assert application is not None
        assert application.application.status is SchemaChangeApplicationStatus.ROLLED_BACK
        rolled_back_after = await Branch.get_by_name(db=db, name=branch_name)
        assert (
            rolled_back_after.status,
            rolled_back_after.graph_version,
            rolled_back_after.rebase_started_at,
        ) == (BranchStatus.NEED_UPGRADE_REBASE, OLDER_GRAPH_VERSION, None)
        rebased_after = await Branch.get_by_name(db=db, name=next_branch_name)
        assert (rebased_after.status, rebased_after.graph_version) == (BranchStatus.OPEN, GRAPH_VERSION)
        assert Timestamp(rebased_after.get_branched_from()) > Timestamp(rebased.get_branched_from())
        await verify_graph(db=db)

    async def test_upgrade_reports_a_branch_whose_validations_could_not_run_as_failed_and_rebases_the_next_branch(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        car_branch_factory: Callable[[str], Awaitable[CarBranch]],
        dependency_provider: Provider,
        memory_cache: MemoryCache,
        workflow_recorder: WorkflowRecorder,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """The next branch has no change, so its rebase has nothing to validate."""
        branch_name = "validations-that-cannot-run"
        next_branch_name = "after-validations-that-cannot-run"
        await car_branch_factory(branch_name)
        await create_branch(db=db, branch_name=next_branch_name)
        not_validated = await mark_for_upgrade_rebase(db=db, branch_name=branch_name)
        rebased = await mark_for_upgrade_rebase(db=db, branch_name=next_branch_name)
        before = await read_branch_state(db=db, branch_name=branch_name)
        capsys.readouterr()

        def get_database_outside_of_validations() -> InfrahubDatabase:
            flow_run = FlowRunContext.get()
            if (
                flow_run is not None
                and flow_run.flow is not None
                and flow_run.flow.name == schema_validate_migrations.name
            ):
                raise ValidationDatabaseError("The database of the validations failed on purpose")
            return db

        expected_message = (
            f"The rebase of branch '{branch_name}' could not run the validations of its schema changes and its data. "
            "The branch is unchanged. Rebase the branch again. If the validations fail to run again, read the error in "
            "the log of the rebase task."
        )
        with override_dependency(
            build_database,
            lambda singleton=True: get_database_outside_of_validations(),  # noqa: ARG005
            dependency_provider=dependency_provider,
        ):
            with pytest.raises(ValidationError, match=f"^{re.escape(expected_message)}$"):
                await rebase_branch_during_upgrade(
                    branch=branch_name, context=build_context(default_branch_scope_class)
                )
            await trigger_rebase_branches(
                db=db, branches=[not_validated, rebased], heartbeat=build_command_heartbeat(cache=memory_cache)
            )

        report = " ".join(capsys.readouterr().out.split())
        assert UPGRADE_REBASE_RESULT.findall(report) == [
            (branch_name, str(not_validated.uuid), "FAILED"),
            (next_branch_name, str(rebased.uuid), "SUCCESS"),
        ]
        assert await read_branch_state(db=db, branch_name=branch_name) == before
        not_validated_after = await Branch.get_by_name(db=db, name=branch_name)
        assert (
            not_validated_after.status,
            not_validated_after.graph_version,
            not_validated_after.rebase_started_at,
        ) == (BranchStatus.NEED_UPGRADE_REBASE, OLDER_GRAPH_VERSION, None)
        rebased_after = await Branch.get_by_name(db=db, name=next_branch_name)
        assert (rebased_after.status, rebased_after.graph_version) == (BranchStatus.OPEN, GRAPH_VERSION)
        await verify_graph(db=db)

    async def test_upgrade_prints_the_unexpected_error_of_a_branch_then_rebases_the_next_branch_and_exits_with_an_error(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        car_branch_factory: Callable[[str], Awaitable[CarBranch]],
        dependency_provider: Provider,
        memory_cache: MemoryCache,
        workflow_recorder: WorkflowRecorder,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """A user deletes the first branch after the upgrade listed the branches to rebase."""
        branch_name = "deleted-during-the-upgrade"
        next_branch_name = "after-the-deleted-branch"
        await car_branch_factory(branch_name)
        await create_branch(db=db, branch_name=next_branch_name)
        deleted = await mark_for_upgrade_rebase(db=db, branch_name=branch_name)
        rebased = await mark_for_upgrade_rebase(db=db, branch_name=next_branch_name)
        await BranchDataDeleter(
            db=db, batch_size=100, schema_change_records=build_schema_change_repository(db=db)
        ).delete(branch=await Branch.get_by_name(db=db, name=branch_name))
        capsys.readouterr()

        with (
            override_dependency(build_database, lambda singleton=True: db, dependency_provider=dependency_provider),  # noqa: ARG005
            pytest.raises(typer.Exit, match=r"^1$"),
        ):
            await trigger_rebase_branches(
                db=db, branches=[deleted, rebased], heartbeat=build_command_heartbeat(cache=memory_cache)
            )

        report = " ".join(capsys.readouterr().out.split())
        assert UPGRADE_REBASE_RESULT.findall(report) == [
            (branch_name, str(deleted.uuid), "FAILED"),
            (next_branch_name, str(rebased.uuid), "SUCCESS"),
        ]
        assert "Traceback (most recent call last)" in report
        assert f"BranchNotFoundError: Branch: {branch_name} not found." in report
        assert report.endswith(
            f"The rebase of 1 branch raised an unexpected error: {branch_name}. Read the errors above, then run "
            "'infrahub upgrade --rebase-branches' again. FAILED"
        )
        rebased_after = await Branch.get_by_name(db=db, name=next_branch_name)
        assert (rebased_after.status, rebased_after.graph_version) == (BranchStatus.OPEN, GRAPH_VERSION)
        await verify_graph(db=db)
