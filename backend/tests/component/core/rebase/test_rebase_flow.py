from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, override

import pytest

from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.branch.tasks import rebase_branch
from infrahub.core.constants.database import DatabaseEdgeType
from infrahub.core.manager import NodeManager
from infrahub.core.rebase.constants import BRANCH_REBASE_LOCK_NAMESPACE
from infrahub.core.rebase.errors import RebaseRolledBackError
from infrahub.core.registry import registry
from infrahub.core.schema_change.constants import SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE
from infrahub.core.timestamp import Timestamp
from infrahub.database.validation import verify_graph
from infrahub.exceptions import RebaseRefusedError, StagedSchemaChangeApplyUnfinishedError
from infrahub.lock import GLOBAL_GRAPH_LOCK, GLOBAL_SCHEMA_LOCK, get_lock_cache_key
from infrahub.message_bus.messages import RefreshRegistryBranches
from infrahub.services.adapters.event import InfrahubEventService
from infrahub.workers.dependencies import build_database, build_event_service, build_message_bus
from tests.adapters.message_bus import BusRecorder
from tests.component.core.rebase.helpers import (
    FIRST_NAME_ON_THE_BRANCH,
    LAST_NAME_ON_THE_BRANCH,
    STOPPED_WORKER_ID,
    USER_ID,
    CarBranch,
    DelegatingGraphRebaser,
    RebaseStopper,
    assert_branch_is_rebased,
    build_context,
    build_orchestrator,
    replace_collaborators,
)
from tests.component.core.schema_change.staging.helpers import leave_stopped_apply_on_branch
from tests.helpers.branch_edges import has_end_time, read_edges
from tests.helpers.branch_state import read_branch_state
from tests.helpers.component import override_worker_component
from tests.helpers.dependency_override import override_dependency
from tests.helpers.lock import build_lock_token
from tests.helpers.stopped_rebase_move import NBR_EDGES_OF_THE_FIRST_BATCH, stop_move_after_its_first_batch

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Generator

    from fast_depends import Provider

    from infrahub.database import InfrahubDatabase
    from tests.adapters.cache import MemoryCache
    from tests.adapters.workflow import WorkflowRecorder
    from tests.helpers.branch_edges import StoredEdge


def read_edges_of_name(edges: dict[str, StoredEdge], name: str) -> list[StoredEdge]:
    """Return the edges that give an attribute the value `name`."""
    return [
        edge
        for edge in edges.values()
        if edge.edge_type == DatabaseEdgeType.HAS_VALUE.value and edge.end.properties.get("value") == name
    ]


class MoveFailedError(Exception):
    """The error of a move of the edges that failed."""


class FailingMoveGraphRebaser(DelegatingGraphRebaser):
    """A graph rebaser whose move raises once its first batch has committed."""

    nbr_moved_edges = 0
    """The number of edges that held the rebase time as their start time when the move raised."""

    @override
    async def move(self, *, branch: Branch, at: Timestamp) -> int:
        await stop_move_after_its_first_batch(db=self.db, branch=branch, at=at)
        edges = await read_edges(db=self.db, branch_name=branch.name)
        self.nbr_moved_edges = len([edge for edge in edges.values() if edge.properties["from"] == at.to_string()])
        raise MoveFailedError("The move of the edges failed")


@pytest.fixture
def run_rebase(
    db: InfrahubDatabase,
    default_branch_scope_class: Branch,
    dependency_provider: Provider,
    memory_cache: MemoryCache,
    workflow_recorder: WorkflowRecorder,
) -> Callable[[str], Awaitable[None]]:
    """Return a function that runs the rebase flow on the branch of the name given, as a task worker runs it."""

    async def run(branch_name: str) -> None:
        context = build_context(default_branch=default_branch_scope_class)
        async with override_worker_component(db=db, cache=memory_cache, dependency_provider=dependency_provider):
            with override_dependency(
                build_database,
                lambda singleton=True: db,  # noqa: ARG005
                dependency_provider=dependency_provider,
            ):
                await rebase_branch(branch=branch_name, context=context)

    return run


@pytest.fixture
def message_bus(dependency_provider: Provider) -> Generator[BusRecorder]:
    """Give each flow of the test a message bus that sends nothing and keeps each message, and an event service on that bus."""
    bus = BusRecorder()
    event_service = InfrahubEventService(message_bus=bus)
    with (
        override_dependency(build_message_bus, lambda: bus, dependency_provider=dependency_provider),
        override_dependency(build_event_service, lambda: event_service, dependency_provider=dependency_provider),
    ):
        yield bus


@dataclass(frozen=True)
class StoppedRebaseCase:
    name: str
    branch_name: str
    stop: Callable[[RebaseStopper, Branch], Awaitable[None]]
    """Leave the branch as a rebase that stopped at one point leaves it."""


STOPPED_REBASE_CASES = [
    StoppedRebaseCase(
        name="before_the_branch_moved",
        branch_name="stopped-before-it-moved",
        stop=RebaseStopper.stop_after_the_first_batch_of_the_move,
    ),
    StoppedRebaseCase(
        name="after_the_branch_moved",
        branch_name="stopped-after-it-moved",
        stop=RebaseStopper.stop_during_the_removal,
    ),
]


class TestRebaseFlow:
    """The tests share one database, and each test rebases a branch of its own.

    The test that changes a car of the default branch that every branch renames runs last.
    """

    async def test_rebase_moves_a_branch_with_no_schema_change_on_either_branch_and_sends_two_branch_refresh_messages(
        self,
        db: InfrahubDatabase,
        car_branch_factory: Callable[[str], Awaitable[CarBranch]],
        memory_cache: MemoryCache,
        message_bus: BusRecorder,
        run_rebase: Callable[[str], Awaitable[None]],
    ) -> None:
        branch_name = "car-names"
        car_branch = await car_branch_factory(branch_name)
        before = await read_branch_state(db=db, branch_name=branch_name)
        [first_name_edge] = read_edges_of_name(edges=before.edges, name=FIRST_NAME_ON_THE_BRANCH)
        assert has_end_time(first_name_edge)
        [last_name_edge] = read_edges_of_name(edges=before.edges, name=LAST_NAME_ON_THE_BRANCH)
        assert not has_end_time(last_name_edge)
        car_of_default_branch = await NodeManager.get_one(
            db=db, id=car_branch.car_of_default_branch_id, branch=branch_name, raise_on_error=True
        )
        assert car_of_default_branch.name.value != car_branch.name_on_default_branch
        graph_lock_key = get_lock_cache_key(name=GLOBAL_GRAPH_LOCK)
        graph_lock_token = build_lock_token(STOPPED_WORKER_ID)
        await memory_cache.set(key=graph_lock_key, value=graph_lock_token)

        await run_rebase(branch_name)

        await assert_branch_is_rebased(
            db=db, branch_name=branch_name, before=before, later_than=Timestamp(before.branched_from)
        )
        edges = await read_edges(db=db, branch_name=branch_name)
        assert read_edges_of_name(edges=edges, name=FIRST_NAME_ON_THE_BRANCH) == []
        assert len(read_edges_of_name(edges=edges, name=LAST_NAME_ON_THE_BRANCH)) == 1
        renamed_car = await NodeManager.get_one(
            db=db, id=car_branch.renamed_car_id, branch=branch_name, raise_on_error=True
        )
        assert renamed_car.name.value == LAST_NAME_ON_THE_BRANCH
        car_of_default_branch = await NodeManager.get_one(
            db=db, id=car_branch.car_of_default_branch_id, branch=branch_name, raise_on_error=True
        )
        assert car_of_default_branch.name.value == car_branch.name_on_default_branch
        # Beside other workers, a rebase leaves the global locks of a worker that has no heartbeat.
        assert await memory_cache.get(key=graph_lock_key) == graph_lock_token
        # The other workers read the branches again once the status of the rebase is set, and once more when the rebase has ended.
        assert [message for message in message_bus.messages if isinstance(message, RefreshRegistryBranches)] == [
            RefreshRegistryBranches(),
            RefreshRegistryBranches(),
        ]

    async def test_rebase_of_a_branch_object_read_before_another_rebase_leaves_a_branch_that_was_rebased_twice(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        car_branch_factory: Callable[[str], Awaitable[CarBranch]],
        memory_cache: MemoryCache,
        workflow_recorder: WorkflowRecorder,
        run_rebase: Callable[[str], Awaitable[None]],
    ) -> None:
        branch_name = "rebased-twice"
        await car_branch_factory(branch_name)
        before = await read_branch_state(db=db, branch_name=branch_name)
        branch_read_before_the_first_rebase = await Branch.get_by_name(db=db, name=branch_name)
        await run_rebase(branch_name)
        after_first_rebase = await read_branch_state(db=db, branch_name=branch_name)
        branched_from_after_first_rebase = Timestamp(after_first_rebase.branched_from)
        assert branched_from_after_first_rebase > Timestamp(before.branched_from)

        orchestrator = await build_orchestrator(
            db=db,
            default_branch=default_branch_scope_class,
            branch=branch_read_before_the_first_rebase,
            cache=memory_cache,
        )
        result = await orchestrator.rebase(
            context=build_context(default_branch=default_branch_scope_class), user_id=USER_ID
        )

        assert result.previous_branched_from == branched_from_after_first_rebase
        await assert_branch_is_rebased(
            db=db, branch_name=branch_name, before=before, later_than=branched_from_after_first_rebase
        )
        assert (await Branch.get_by_name(db=db, name=branch_name)).branched_from == result.rebase_at.to_string()
        assert branch_read_before_the_first_rebase.branched_from == result.rebase_at.to_string()

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in STOPPED_REBASE_CASES])
    async def test_next_rebase_ends_a_stopped_rebase_then_rebases_the_branch(
        self,
        case: StoppedRebaseCase,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        car_branch_factory: Callable[[str], Awaitable[CarBranch]],
        no_grace_period: None,
        memory_cache: MemoryCache,
        workflow_recorder: WorkflowRecorder,
        run_rebase: Callable[[str], Awaitable[None]],
    ) -> None:
        car_branch = await car_branch_factory(case.branch_name)
        before = await read_branch_state(db=db, branch_name=case.branch_name)
        stopper = RebaseStopper(db=db, default_branch=default_branch_scope_class, cache=memory_cache)
        await case.stop(stopper, car_branch.branch)
        # A worker that stopped during a rebase leaves its token in the rebase lock of the branch.
        rebase_lock_key = get_lock_cache_key(name=case.branch_name, namespace=BRANCH_REBASE_LOCK_NAMESPACE)
        await memory_cache.set(key=rebase_lock_key, value=build_lock_token(STOPPED_WORKER_ID))
        stopped = await Branch.get_by_name(db=db, name=case.branch_name)
        assert stopped.status is BranchStatus.NEED_REBASE
        assert stopped.rebase_started_at is not None

        await run_rebase(case.branch_name)

        assert await memory_cache.get(key=rebase_lock_key) is None
        await assert_branch_is_rebased(
            db=db, branch_name=case.branch_name, before=before, later_than=Timestamp(stopped.get_branched_from())
        )

    async def test_rebase_is_refused_for_a_branch_whose_staged_apply_stopped_and_changes_nothing(
        self,
        db: InfrahubDatabase,
        car_branch_factory: Callable[[str], Awaitable[CarBranch]],
        memory_cache: MemoryCache,
        run_rebase: Callable[[str], Awaitable[None]],
    ) -> None:
        branch_name = "stopped-apply"
        await car_branch_factory(branch_name)
        await leave_stopped_apply_on_branch(
            db=db, cache=memory_cache, branch_name=branch_name, lock_holder=STOPPED_WORKER_ID
        )
        apply_lock_key = get_lock_cache_key(name=branch_name, namespace=SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE)
        schema_lock_key = get_lock_cache_key(name=GLOBAL_SCHEMA_LOCK)
        await memory_cache.set(key=schema_lock_key, value=build_lock_token(STOPPED_WORKER_ID))
        locks_of_the_apply = {key: memory_cache.storage[key] for key in (apply_lock_key, schema_lock_key)}
        before = await read_branch_state(db=db, branch_name=branch_name)
        stored_before = await Branch.get_by_name(db=db, name=branch_name)

        expected_message = (
            f"An apply of the schema change staged on branch '{branch_name}' stopped before it ended. "
            f"Run 'infrahub recover apply {branch_name}' to roll it back."
        )
        with pytest.raises(StagedSchemaChangeApplyUnfinishedError, match=f"^{re.escape(expected_message)}$"):
            await run_rebase(branch_name)

        assert await read_branch_state(db=db, branch_name=branch_name) == before
        stored = await Branch.get_by_name(db=db, name=branch_name)
        assert stored.model_dump() == stored_before.model_dump()
        assert (stored.status, stored.rebase_started_at, stored.status_before_rebase) == (
            BranchStatus.OPEN,
            None,
            None,
        )
        assert {key: await memory_cache.get(key=key) for key in locks_of_the_apply} == locks_of_the_apply
        await verify_graph(db=db)

    async def test_rebase_whose_move_fails_after_its_first_batch_raises_that_it_was_rolled_back_and_leaves_the_branch_as_before(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        car_branch_factory: Callable[[str], Awaitable[CarBranch]],
        memory_cache: MemoryCache,
        workflow_recorder: WorkflowRecorder,
    ) -> None:
        branch_name = "move-that-fails"
        branch = (await car_branch_factory(branch_name)).branch
        before = await read_branch_state(db=db, branch_name=branch_name)
        orchestrator = await build_orchestrator(
            db=db, default_branch=default_branch_scope_class, branch=branch, cache=memory_cache
        )
        graph_rebaser = FailingMoveGraphRebaser(db=db, graph_rebaser=orchestrator.graph_rebaser)

        expected_message = (
            f"Failed to rebase branch '{branch_name}'. The rebase was rolled back and the branch is unchanged. "
            "Rebase the branch again."
        )
        with pytest.raises(RebaseRolledBackError, match=f"^{re.escape(expected_message)}$") as exc_info:
            await replace_collaborators(orchestrator, graph_rebaser=graph_rebaser).rebase(
                context=build_context(default_branch=default_branch_scope_class), user_id=USER_ID
            )

        assert isinstance(exc_info.value.__cause__, MoveFailedError)
        assert graph_rebaser.nbr_moved_edges == NBR_EDGES_OF_THE_FIRST_BATCH
        assert await read_branch_state(db=db, branch_name=branch_name) == before
        assert (before.status, before.rebase_started_at, before.status_before_rebase) == (
            BranchStatus.OPEN,
            None,
            None,
        )
        await verify_graph(db=db)

    async def test_rebase_refused_for_a_conflict_leaves_the_branch_with_the_status_that_it_had(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        car_branch_factory: Callable[[str], Awaitable[CarBranch]],
        run_rebase: Callable[[str], Awaitable[None]],
    ) -> None:
        branch_name = "conflicting-names"
        car_branch = await car_branch_factory(branch_name)
        car = await NodeManager.get_one(
            db=db, id=car_branch.renamed_car_id, branch=default_branch_scope_class, raise_on_error=True
        )
        car.name.value = "accord-hybrid"
        await car.save(db=db)
        car_branch.branch.status = BranchStatus.NEED_UPGRADE_REBASE
        await car_branch.branch.save(db=db)
        before = await read_branch_state(db=db, branch_name=branch_name)

        expected_message = (
            f"Branch {branch_name} contains conflicts with the default branch that must be addressed before rebasing."
            " Resolve these conflicts in favor of the branch, in a proposed change or with the ResolveDiffConflict"
            " mutation, or update the data so that both branches agree:"
            f" data/{car_branch.renamed_car_id}/human_friendly_id/value, data/{car_branch.renamed_car_id}/name/value."
        )
        with pytest.raises(RebaseRefusedError, match=f"^{re.escape(expected_message)}$"):
            await run_rebase(branch_name)

        assert await read_branch_state(db=db, branch_name=branch_name) == before
        assert (before.status, before.rebase_started_at, before.status_before_rebase) == (
            BranchStatus.NEED_UPGRADE_REBASE,
            None,
            None,
        )
        assert registry.branch[branch_name].status is BranchStatus.NEED_UPGRADE_REBASE
        await verify_graph(db=db)
