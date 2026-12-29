from __future__ import annotations

from typing import TYPE_CHECKING, override

import pytest

from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.branch.tasks import end_stopped_rebase
from infrahub.core.initialization import create_branch
from infrahub.core.node import Node
from infrahub.core.rebase.constants import BRANCH_REBASE_LOCK_NAMESPACE
from infrahub.core.registry import registry
from infrahub.database.validation import verify_graph
from infrahub.exceptions import BranchNotFoundError
from infrahub.lock import get_lock_cache_key
from infrahub.message_bus.messages import RefreshRegistryBranches
from infrahub.services import InfrahubServices
from infrahub.services.adapters.workflow.local import WorkflowLocalExecution
from infrahub.tasks.merge_watcher import detect_failed_merges
from infrahub.workers.dependencies import build_database, build_message_bus
from tests.adapters.message_bus import BusRecorder
from tests.helpers.branch_edges import holds_previous_start_time
from tests.helpers.branch_state import read_branch_state
from tests.helpers.component import override_worker_component
from tests.helpers.dependency_override import override_dependency
from tests.helpers.lock import build_lock_token
from tests.helpers.stopped_rebase_move import (
    NBR_EDGES_OF_THE_FIRST_BATCH,
    stop_rebase_after_the_first_batch_of_its_move,
)

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Generator

    from fast_depends import Provider

    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase
    from infrahub.message_bus import InfrahubMessage
    from infrahub.message_bus.types import MessageTTL
    from infrahub.services.component import InfrahubComponent
    from tests.adapters.cache import MemoryCache

BRANCH_NAME = "car-changes"
STOPPED_WORKER_ID = "task-worker-2"


class StatusReadingBus(BusRecorder):
    """A bus that keeps each message, with the status that the database holds for the branch when the message is sent."""

    def __init__(self, *, db: InfrahubDatabase) -> None:
        super().__init__()
        self.db = db
        self.stored_statuses: list[BranchStatus] = []

    @override
    async def publish(
        self, message: InfrahubMessage, routing_key: str, delay: MessageTTL | None = None, is_retry: bool = False
    ) -> None:
        await super().publish(message=message, routing_key=routing_key, delay=delay, is_retry=is_retry)
        self.stored_statuses.append((await Branch.get_by_name(db=self.db, name=BRANCH_NAME)).status)


@pytest.fixture
async def worker_component(
    db: InfrahubDatabase, dependency_provider: Provider, memory_cache: MemoryCache
) -> AsyncGenerator[InfrahubComponent]:
    """Give each flow of the test the database of the test and the component of an active task worker."""
    async with override_worker_component(
        db=db, cache=memory_cache, dependency_provider=dependency_provider
    ) as component:
        with override_dependency(build_database, lambda singleton=True: db, dependency_provider=dependency_provider):  # noqa: ARG005
            yield component


@pytest.fixture
def message_bus(db: InfrahubDatabase, dependency_provider: Provider) -> Generator[StatusReadingBus]:
    """Give each flow of the test a message bus that sends nothing and keeps each message."""
    bus = StatusReadingBus(db=db)
    with override_dependency(build_message_bus, lambda: bus, dependency_provider=dependency_provider):
        yield bus


@pytest.fixture
async def branch_with_new_cars(db: InfrahubDatabase, default_branch: Branch, car_person_schema: SchemaBranch) -> Branch:
    """A branch that created two cars, which gives the move of a rebase more than one batch at a batch size of 2."""
    owner = await Node.init(db=db, schema="TestPerson", branch=default_branch)
    await owner.new(db=db, name="John", height=180)
    await owner.save(db=db)
    branch = await create_branch(db=db, branch_name=BRANCH_NAME)
    for name in ("volt", "bolt"):
        car = await Node.init(db=db, schema="TestCar", branch=branch)
        await car.new(db=db, name=name, nbr_seats=4, is_electric=True, owner=owner.id)
        await car.save(db=db)
    return branch


async def test_merge_watcher_ends_a_stopped_rebase_whose_lock_a_worker_that_is_not_active_holds(
    db: InfrahubDatabase,
    default_branch: Branch,
    branch_with_new_cars: Branch,
    no_grace_period: None,
    memory_cache: MemoryCache,
    worker_component: InfrahubComponent,
    message_bus: StatusReadingBus,
) -> None:
    """The other workers are told to read the branches again once the branch has its status back."""
    branch_with_new_cars.status = BranchStatus.NEED_UPGRADE_REBASE
    await branch_with_new_cars.save(db=db)
    before = await read_branch_state(db=db, branch_name=BRANCH_NAME)
    await stop_rebase_after_the_first_batch_of_its_move(db=db, branch=branch_with_new_cars)
    rebase_lock_key = get_lock_cache_key(name=BRANCH_NAME, namespace=BRANCH_REBASE_LOCK_NAMESPACE)
    await memory_cache.set(key=rebase_lock_key, value=build_lock_token(worker_id=STOPPED_WORKER_ID))
    stopped = await read_branch_state(db=db, branch_name=BRANCH_NAME)
    assert stopped.status is BranchStatus.NEED_REBASE
    assert stopped.rebase_started_at is not None
    assert len([edge for edge in stopped.edges.values() if holds_previous_start_time(edge)]) == (
        NBR_EDGES_OF_THE_FIRST_BATCH
    )
    service = await InfrahubServices.new(
        database=db,
        cache=memory_cache,
        component=worker_component,
        message_bus=BusRecorder(),
        workflow=WorkflowLocalExecution(),
    )

    await detect_failed_merges(service=service)

    assert await read_branch_state(db=db, branch_name=BRANCH_NAME) == before
    assert before.status is BranchStatus.NEED_UPGRADE_REBASE
    assert before.rebase_started_at is None
    assert await memory_cache.get(key=rebase_lock_key) is None
    assert registry.branch[BRANCH_NAME].status is BranchStatus.NEED_UPGRADE_REBASE
    assert message_bus.messages == [RefreshRegistryBranches()]
    assert message_bus.stored_statuses == [BranchStatus.NEED_UPGRADE_REBASE]
    await verify_graph(db=db)


async def test_task_changes_nothing_while_an_active_worker_holds_the_rebase_lock_of_the_branch(
    db: InfrahubDatabase,
    default_branch: Branch,
    branch_with_new_cars: Branch,
    no_grace_period: None,
    memory_cache: MemoryCache,
    worker_component: InfrahubComponent,
    message_bus: StatusReadingBus,
) -> None:
    await stop_rebase_after_the_first_batch_of_its_move(db=db, branch=branch_with_new_cars)
    [active_worker_id] = await worker_component.list_active_worker_ids()
    rebase_lock_key = get_lock_cache_key(name=BRANCH_NAME, namespace=BRANCH_REBASE_LOCK_NAMESPACE)
    lock_token = build_lock_token(worker_id=active_worker_id)
    await memory_cache.set(key=rebase_lock_key, value=lock_token)
    during_the_rebase = await read_branch_state(db=db, branch_name=BRANCH_NAME)
    assert during_the_rebase.status is BranchStatus.NEED_REBASE
    assert len([edge for edge in during_the_rebase.edges.values() if holds_previous_start_time(edge)]) == (
        NBR_EDGES_OF_THE_FIRST_BATCH
    )

    await end_stopped_rebase(branch=BRANCH_NAME)

    assert await read_branch_state(db=db, branch_name=BRANCH_NAME) == during_the_rebase
    assert await memory_cache.get(key=rebase_lock_key) == lock_token
    assert message_bus.messages == []


async def test_task_ends_with_no_error_for_a_branch_that_no_longer_exists(
    db: InfrahubDatabase, default_branch: Branch, no_grace_period: None, worker_component: InfrahubComponent
) -> None:
    branches_before = {branch.name for branch in await Branch.get_list(db=db)}

    await end_stopped_rebase(branch="deleted-branch")

    assert {branch.name for branch in await Branch.get_list(db=db)} == branches_before
    with pytest.raises(BranchNotFoundError, match=r"^Branch: deleted-branch not found\.$"):
        await Branch.get_by_name(db=db, name="deleted-branch")


async def test_task_raises_at_each_run_and_leaves_the_branch_need_rebase_when_the_end_of_the_rebase_fails(
    db: InfrahubDatabase,
    default_branch: Branch,
    branch_with_new_cars: Branch,
    no_grace_period: None,
    worker_component: InfrahubComponent,
) -> None:
    """A branch that holds the start time of a rebase and no status from before it cannot be restored."""
    await stop_rebase_after_the_first_batch_of_its_move(db=db, branch=branch_with_new_cars)
    # No save writes the status from before a rebase, so the test removes it itself.
    await db.execute_query(
        query="""
        MATCH (n:Branch {name: $name})
        REMOVE n.status_before_rebase
        """,
        params={"name": BRANCH_NAME},
        name="test_remove_the_status_from_before_a_rebase",
    )
    stopped = await read_branch_state(db=db, branch_name=BRANCH_NAME)
    assert stopped.status is BranchStatus.NEED_REBASE
    assert stopped.rebase_started_at is not None
    assert stopped.status_before_rebase is None

    for _ in range(2):
        with pytest.raises(ValueError, match=rf"^Branch '{BRANCH_NAME}' holds no status from before a rebase$"):
            await end_stopped_rebase(branch=BRANCH_NAME)

        after = await Branch.get_by_name(db=db, name=BRANCH_NAME)
        assert after.status is BranchStatus.NEED_REBASE
        assert after.rebase_started_at == stopped.rebase_started_at
    await verify_graph(db=db)
