from __future__ import annotations

import asyncio
import re
from dataclasses import replace
from typing import TYPE_CHECKING

import pytest

from infrahub import lock
from infrahub.cli.db import mark_branches_needing_rebase
from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.diff.coordinator import DiffCoordinator
from infrahub.core.diff.diff_locker import DiffLocker
from infrahub.core.graph import GRAPH_VERSION
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.query.branch import REBASE_PREVIOUS_FROM_PROPERTY
from infrahub.core.rebase.constants import BRANCH_REBASE_LOCK_NAMESPACE
from infrahub.core.rebase.gate import RebaseGate
from infrahub.core.rebase.graph_rebaser import BranchGraphRebaser
from infrahub.core.rebase.rebase_locker import RebaseLocker
from infrahub.core.rebase.refresh_announcer import SilentBranchRefreshAnnouncer
from infrahub.core.rebase.state_store import RebaseBranchStateStore
from infrahub.core.rebase.stopped_rebase_ender import StoppedRebaseEnder, StoppedRebaseOutcome
from infrahub.core.registry import registry
from infrahub.core.schema import SchemaRoot
from infrahub.core.schema_change.staging.apply_state import StagedApplyStateReader
from infrahub.core.timestamp import Timestamp
from infrahub.database.validation import verify_graph
from infrahub.dependencies.registry import get_component_registry
from infrahub.locks.cleaner import StaleLockCleaner
from tests.adapters.worker_liveness import StaticWorkerLiveness
from tests.component.core.rebase.helpers import (
    REBASE_DEADLINE_SECONDS,
    CarBranch,
    RebaseStopper,
    RemovalStoppedError,
    assert_branch_is_rebased,
    build_context,
    build_ender,
    build_orchestrator_whose_removal_stops,
    describe_stopped_removal,
    read_hash_of_schema_in_database,
)
from tests.helpers.branch_edges import has_end_time, holds_previous_start_time, read_edges
from tests.helpers.branch_state import read_branch_state
from tests.helpers.constants import LOCK_WAIT_TIMEOUT_SECONDS
from tests.helpers.lock import wait_until_waiting
from tests.helpers.schema.tag import TAG
from tests.helpers.schema_load import load_schema_on_branch
from tests.helpers.stopped_rebase_move import (
    NBR_EDGES_OF_THE_FIRST_BATCH,
    stop_rebase_after_the_first_batch_of_its_move,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase
    from infrahub.lock import InfrahubLock
    from tests.adapters.cache import MemoryCache
    from tests.adapters.lock import LockTimeline
    from tests.adapters.workflow import WorkflowRecorder

BATCH_SIZE = 2
"""Smaller than the number of edges that each pass changes, so that each pass needs several batches."""

BRANCH_NAME = "car-changes"
USER_ID = "17a41f28-3bbd-4b6d-9b55-6f0c5d2a8e11"
OLDER_GRAPH_VERSION = GRAPH_VERSION - 1


async def _create_car(db: InfrahubDatabase, branch: Branch, name: str, owner: Node) -> Node:
    car = await Node.init(db=db, schema="TestCar", branch=branch)
    await car.new(db=db, name=name, nbr_seats=4, is_electric=False, owner=owner.id)
    await car.save(db=db)
    return car


async def create_branch_with_car_changes(db: InfrahubDatabase, default_branch: Branch) -> Branch:
    """Create a branch that creates two cars and changes twice a value of a car of the default branch.

    The second change ends the edge of the first one, so the branch holds an edge that it closed.
    """
    owner = await Node.init(db=db, schema="TestPerson", branch=default_branch)
    await owner.new(db=db, name="John", height=180)
    await owner.save(db=db)
    changed_car = await _create_car(db=db, branch=default_branch, name="accord", owner=owner)
    branch = await create_branch(db=db, branch_name=BRANCH_NAME)
    for name in ("volt", "bolt"):
        await _create_car(db=db, branch=branch, name=name, owner=owner)
    for nbr_seats in (7, 9):
        car = await NodeManager.get_one(db=db, id=changed_car.id, branch=branch, raise_on_error=True)
        car.nbr_seats.value = nbr_seats
        await car.save(db=db)
    return branch


async def stop_rebase_after_its_move(db: InfrahubDatabase, branch: Branch) -> None:
    """Leave the branch as a rebase that stopped once the branch had moved to the rebase time."""
    rebase_started_at = Timestamp()
    await RebaseBranchStateStore(db=db, branch_registry=registry).start(branch=branch, at=rebase_started_at)
    rebase_at = Timestamp()
    assert rebase_at > rebase_started_at
    await BranchGraphRebaser(db=db, batch_size=BATCH_SIZE).move(branch=branch, at=rebase_at)
    branch.branched_from = rebase_at.to_string()
    await branch.save(db=db)


async def assert_second_call_ends_nothing(db: InfrahubDatabase, ender: StoppedRebaseEnder, branch: Branch) -> None:
    stored_before = await Branch.get_by_name(name=branch.name, db=db)
    edges_before = await read_edges(db=db, branch_name=branch.name)

    outcome = await ender.end(branch=branch, user_id=USER_ID)

    assert outcome is StoppedRebaseOutcome.NOTHING_TO_END
    assert await read_edges(db=db, branch_name=branch.name) == edges_before
    assert (await Branch.get_by_name(name=branch.name, db=db)).model_dump() == stored_before.model_dump()


@pytest.fixture
def state_store(db: InfrahubDatabase, default_branch: Branch) -> RebaseBranchStateStore:
    return RebaseBranchStateStore(db=db, branch_registry=registry)


@pytest.fixture
def graph_rebaser(db: InfrahubDatabase) -> BranchGraphRebaser:
    return BranchGraphRebaser(db=db, batch_size=BATCH_SIZE)


@pytest.fixture
def ender(
    graph_rebaser: BranchGraphRebaser, state_store: RebaseBranchStateStore, memory_cache: MemoryCache
) -> StoppedRebaseEnder:
    """The ender for a caller that holds the rebase lock, which reads no worker and sends no message."""
    worker_liveness = StaticWorkerLiveness(active_worker_ids=set())
    lock_cleaner = StaleLockCleaner(cache=memory_cache, worker_liveness=worker_liveness)
    return StoppedRebaseEnder(
        rebase_gate=RebaseGate(
            state_reader=StagedApplyStateReader(
                cache=memory_cache,
                worker_liveness=worker_liveness,
                grace_period_seconds=0,
                lock_namespace=BRANCH_REBASE_LOCK_NAMESPACE,
            ),
            clock=Timestamp,
        ),
        rebase_locker=RebaseLocker(
            lock_cleaner=lock_cleaner, lock_registry=lock.registry, branch_refresher=state_store
        ),
        lock_cleaner=lock_cleaner,
        lock_registry=lock.registry,
        refresh_announcer=SilentBranchRefreshAnnouncer(),
        graph_rebaser=graph_rebaser,
        state_store=state_store,
    )


async def test_end_restores_the_edges_and_the_status_of_a_branch_whose_rebase_stopped_during_its_move(
    db: InfrahubDatabase,
    default_branch: Branch,
    car_person_schema: SchemaBranch,
    ender: StoppedRebaseEnder,
) -> None:
    branch = await create_branch_with_car_changes(db=db, default_branch=default_branch)
    branch.status = BranchStatus.NEED_UPGRADE_REBASE
    await branch.save(db=db)
    stored_before = await Branch.get_by_name(name=BRANCH_NAME, db=db)
    edges_before = await read_edges(db=db, branch_name=BRANCH_NAME)
    await stop_rebase_after_the_first_batch_of_its_move(db=db, branch=branch)
    edges_after_stop = await read_edges(db=db, branch_name=BRANCH_NAME)
    assert len([edge for edge in edges_after_stop.values() if holds_previous_start_time(edge)]) == (
        NBR_EDGES_OF_THE_FIRST_BATCH
    )
    assert (await Branch.get_by_name(name=BRANCH_NAME, db=db)).status == BranchStatus.NEED_REBASE

    outcome = await ender.end(branch=branch, user_id=USER_ID)

    assert outcome is StoppedRebaseOutcome.STATUS_RESTORED
    assert await read_edges(db=db, branch_name=BRANCH_NAME) == edges_before
    stored = await Branch.get_by_name(name=BRANCH_NAME, db=db)
    assert stored.status == BranchStatus.NEED_UPGRADE_REBASE
    assert stored.branched_from == stored_before.branched_from
    assert stored.schema_hash == stored_before.schema_hash
    assert stored.rebase_started_at is None
    assert stored.status_before_rebase is None
    assert stored.updated_by == USER_ID
    cached = registry.branch[BRANCH_NAME]
    assert cached.status == BranchStatus.NEED_UPGRADE_REBASE
    assert cached.rebase_started_at is None
    await verify_graph(db=db)
    await assert_second_call_ends_nothing(db=db, ender=ender, branch=branch)


async def test_end_finishes_the_rebase_of_a_branch_that_stopped_after_the_branch_moved_to_the_rebase_time(
    db: InfrahubDatabase,
    default_branch: Branch,
    car_person_schema: SchemaBranch,
    state_store: RebaseBranchStateStore,
    graph_rebaser: BranchGraphRebaser,
    ender: StoppedRebaseEnder,
) -> None:
    branch = await create_branch_with_car_changes(db=db, default_branch=default_branch)
    stored_before = await Branch.get_by_name(name=BRANCH_NAME, db=db)
    rebase_started_at = Timestamp()
    await state_store.start(branch=branch, at=rebase_started_at)
    rebase_at = Timestamp()
    assert rebase_at > rebase_started_at
    await graph_rebaser.move(branch=branch, at=rebase_at)
    branch.branched_from = rebase_at.to_string()
    await branch.save(db=db)
    edges_after_move = await read_edges(db=db, branch_name=BRANCH_NAME)
    closed_edges = [edge for edge in edges_after_move.values() if has_end_time(edge)]
    assert closed_edges
    assert all(edge.properties["to"] < rebase_at.to_string() for edge in closed_edges)
    assert any(holds_previous_start_time(edge) for edge in edges_after_move.values())

    outcome = await ender.end(branch=branch, user_id=USER_ID)

    assert outcome is StoppedRebaseOutcome.FINISHED
    assert await read_edges(db=db, branch_name=BRANCH_NAME) == {
        edge_id: replace(
            edge,
            properties={
                name: value for name, value in edge.properties.items() if name != REBASE_PREVIOUS_FROM_PROPERTY
            },
        )
        for edge_id, edge in edges_after_move.items()
        if not has_end_time(edge)
    }
    stored = await Branch.get_by_name(name=BRANCH_NAME, db=db)
    assert stored.status == BranchStatus.OPEN
    assert stored.branched_from == rebase_at.to_string()
    assert stored.schema_hash == stored_before.schema_hash
    assert stored.rebase_started_at is None
    assert stored.status_before_rebase is None
    assert stored.updated_by == USER_ID
    cached = registry.branch[BRANCH_NAME]
    assert cached.status == BranchStatus.OPEN
    assert cached.branched_from == rebase_at.to_string()
    assert cached.rebase_started_at is None
    await verify_graph(db=db)
    await assert_second_call_ends_nothing(db=db, ender=ender, branch=branch)


async def test_end_gives_need_upgrade_rebase_to_a_branch_that_an_upgrade_marked_after_its_rebase_stopped(
    db: InfrahubDatabase,
    default_branch: Branch,
    car_person_schema: SchemaBranch,
    ender: StoppedRebaseEnder,
) -> None:
    branch = await create_branch_with_car_changes(db=db, default_branch=default_branch)
    branch.graph_version = OLDER_GRAPH_VERSION
    await branch.save(db=db)
    await stop_rebase_after_its_move(db=db, branch=branch)
    stopped = await Branch.get_by_name(name=BRANCH_NAME, db=db)
    assert stopped.status == BranchStatus.NEED_REBASE
    assert stopped.status_before_rebase == BranchStatus.OPEN

    marked_branches = await mark_branches_needing_rebase(db=db)

    assert [marked_branch.name for marked_branch in marked_branches] == [BRANCH_NAME]
    marked = await Branch.get_by_name(name=BRANCH_NAME, db=db)
    assert marked.status == BranchStatus.NEED_REBASE
    assert marked.status_before_rebase == BranchStatus.NEED_UPGRADE_REBASE
    assert marked.rebase_started_at == stopped.rebase_started_at

    outcome = await ender.end(branch=marked, user_id=USER_ID)

    assert outcome is StoppedRebaseOutcome.FINISHED
    stored = await Branch.get_by_name(name=BRANCH_NAME, db=db)
    assert stored.status == BranchStatus.NEED_UPGRADE_REBASE
    assert stored.graph_version == OLDER_GRAPH_VERSION
    assert stored.rebase_started_at is None
    assert stored.status_before_rebase is None
    assert registry.branch[BRANCH_NAME].status == BranchStatus.NEED_UPGRADE_REBASE
    await verify_graph(db=db)


async def hold_lock(held_lock: InfrahubLock, is_held: asyncio.Event, is_released: asyncio.Event) -> None:
    """Hold the lock from the time `is_held` is set until `is_released` is set.

    Raises:
        TimeoutError: When `is_released` is not set within the deadline of a rebase.

    """
    async with held_lock:
        is_held.set()
        await asyncio.wait_for(is_released.wait(), timeout=REBASE_DEADLINE_SECONDS)


class TestEndOfARebaseThatStoppedAfterTheBranchMoved:
    """The tests share one database that holds the core schema, and each test ends the stopped rebase of a branch of its own.

    The rebase of each test is run by the orchestrator, and stops once the first batch of its removal of the stored
    start times has committed. The test that adds a kind on the default branch runs last.
    """

    async def test_end_finishes_a_rebase_that_stopped_during_the_removal_of_the_stored_start_times(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        car_branch_factory: Callable[[str], Awaitable[CarBranch]],
        memory_cache: MemoryCache,
        workflow_recorder: WorkflowRecorder,
    ) -> None:
        branch_name = "stopped-during-removal"
        car_branch = await car_branch_factory(branch_name)
        before = await read_branch_state(db=db, branch_name=branch_name)
        stopper = RebaseStopper(db=db, default_branch=default_branch_scope_class, cache=memory_cache)
        await stopper.stop_during_the_removal(car_branch.branch)
        stopped = await Branch.get_by_name(db=db, name=branch_name)
        assert stopped.status is BranchStatus.NEED_REBASE
        assert stopped.rebase_started_at is not None
        rebase_at = Timestamp(stopped.get_branched_from())
        assert rebase_at > Timestamp(stopped.rebase_started_at)
        edges_after_stop = await read_edges(db=db, branch_name=branch_name)
        nbr_edges_that_hold_a_start_time = len(
            [edge for edge in edges_after_stop.values() if holds_previous_start_time(edge)]
        )
        assert 0 < nbr_edges_that_hold_a_start_time == len(edges_after_stop) - NBR_EDGES_OF_THE_FIRST_BATCH

        outcome = await build_ender(db=db).end(branch=stopped, user_id=USER_ID)

        assert outcome is StoppedRebaseOutcome.FINISHED
        await assert_branch_is_rebased(
            db=db, branch_name=branch_name, before=before, later_than=Timestamp(before.branched_from)
        )
        assert (await Branch.get_by_name(db=db, name=branch_name)).branched_from == rebase_at.to_string()

    async def test_end_finishes_a_stopped_rebase_that_requested_its_diff_while_a_diff_update_was_in_progress(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        car_branch_factory: Callable[[str], Awaitable[CarBranch]],
        memory_cache: MemoryCache,
        workflow_recorder: WorkflowRecorder,
        recording_lock_timeline: LockTimeline,
    ) -> None:
        """The rebase waits for the diff lock that another task holds, and first receives the diff stored before it started."""
        branch_name = "diff-update-in-progress"
        car_branch = await car_branch_factory(branch_name)
        before = await read_branch_state(db=db, branch_name=branch_name)
        diff_coordinator = await get_component_registry().get_component(
            DiffCoordinator, db=db, branch=car_branch.branch
        )
        diff_of_the_update_in_progress = await diff_coordinator.update_branch_diff(
            base_branch=default_branch_scope_class, diff_branch=car_branch.branch
        )
        orchestrator = await build_orchestrator_whose_removal_stops(
            db=db,
            default_branch=default_branch_scope_class,
            branch=await Branch.get_by_name(db=db, name=branch_name),
            cache=memory_cache,
        )
        diff_lock = DiffLocker().acquire_lock(
            target_branch_name=default_branch_scope_class.name, source_branch_name=branch_name, is_incremental=True
        )
        is_held = asyncio.Event()
        is_released = asyncio.Event()
        update_in_progress = asyncio.create_task(hold_lock(diff_lock, is_held, is_released))
        await asyncio.wait_for(is_held.wait(), timeout=LOCK_WAIT_TIMEOUT_SECONDS)
        rebase = asyncio.create_task(
            orchestrator.rebase(context=build_context(default_branch=default_branch_scope_class), user_id=USER_ID)
        )
        try:
            try:
                await wait_until_waiting(timeline=recording_lock_timeline, name=diff_lock.name)
            finally:
                is_released.set()
                await asyncio.wait_for(update_in_progress, timeout=LOCK_WAIT_TIMEOUT_SECONDS)
            with pytest.raises(
                RemovalStoppedError, match=f"^{re.escape(describe_stopped_removal(branch_name=branch_name))}$"
            ):
                await asyncio.wait_for(rebase, timeout=REBASE_DEADLINE_SECONDS)
        finally:
            rebase.cancel()
            await asyncio.wait([rebase], timeout=LOCK_WAIT_TIMEOUT_SECONDS)
        stopped = await Branch.get_by_name(db=db, name=branch_name)
        assert stopped.status is BranchStatus.NEED_REBASE
        assert stopped.rebase_started_at is not None
        rebase_started_at = Timestamp(stopped.rebase_started_at)
        assert diff_of_the_update_in_progress.to_time < rebase_started_at
        edges_after_stop = await read_edges(db=db, branch_name=branch_name)
        assert len([edge for edge in edges_after_stop.values() if holds_previous_start_time(edge)]) > 0

        outcome = await build_ender(db=db).end(branch=stopped, user_id=USER_ID)

        assert outcome is StoppedRebaseOutcome.FINISHED
        await assert_branch_is_rebased(db=db, branch_name=branch_name, before=before, later_than=rebase_started_at)

    async def test_end_finishes_a_stopped_rebase_that_took_a_kind_added_on_the_default_branch(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        car_branch_factory: Callable[[str], Awaitable[CarBranch]],
        memory_cache: MemoryCache,
        workflow_recorder: WorkflowRecorder,
    ) -> None:
        branch_name = "kind-added-on-default-branch"
        await car_branch_factory(branch_name)
        await load_schema_on_branch(
            db=db, branch=default_branch_scope_class, schema=SchemaRoot(version="1.0", nodes=[TAG])
        )
        before = await read_branch_state(db=db, branch_name=branch_name)
        assert before.schema_hash is not None
        assert before.schema_hash.main != default_branch_scope_class.active_schema_hash.main
        stopper = RebaseStopper(db=db, default_branch=default_branch_scope_class, cache=memory_cache)
        await stopper.stop_during_the_removal(await Branch.get_by_name(db=db, name=branch_name))
        stopped = await Branch.get_by_name(db=db, name=branch_name)
        assert stopped.status is BranchStatus.NEED_REBASE
        assert stopped.rebase_started_at is not None
        assert Timestamp(stopped.get_branched_from()) > Timestamp(stopped.rebase_started_at)
        edges_after_stop = await read_edges(db=db, branch_name=branch_name)
        assert len([edge for edge in edges_after_stop.values() if holds_previous_start_time(edge)]) > 0
        hash_after_stop = stopped.active_schema_hash.main
        assert hash_after_stop != before.schema_hash.main

        outcome = await build_ender(db=db).end(branch=stopped, user_id=USER_ID)

        assert outcome is StoppedRebaseOutcome.FINISHED
        stored = await Branch.get_by_name(db=db, name=branch_name)
        assert stored.status is BranchStatus.OPEN
        assert stored.rebase_started_at is None
        assert stored.status_before_rebase is None
        edges = await read_edges(db=db, branch_name=branch_name)
        assert [edge for edge in edges.values() if holds_previous_start_time(edge) or has_end_time(edge)] == []
        assert stored.active_schema_hash.main == hash_after_stop
        assert stored.active_schema_hash.main == await read_hash_of_schema_in_database(db=db, branch_name=branch_name)
        assert stored.active_schema_hash.main == default_branch_scope_class.active_schema_hash.main
        await verify_graph(db=db)
