from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub.components import ComponentType
from infrahub.message_bus.types import KVTTL
from infrahub.services import InfrahubServices
from infrahub.services.component import (
    COMPONENT_API_SERVER,
    COMPONENT_GIT_AGENT,
    RESOURCE_KEY_PREFIX,
    CommandHeartbeatWriter,
    InfrahubComponent,
    WorkerHeartbeatReader,
    WorkerHeartbeatWriter,
    WorkerInfo,
)
from infrahub.tasks.recurring import trigger_resource_refresh
from infrahub.telemetry.resources import ProcessResources, WorkerResourceReading
from infrahub.worker import WORKER_IDENTITY
from tests.adapters.cache import MemoryCache
from tests.adapters.machine import FixedMachine
from tests.adapters.message_bus import BusRecorder

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from infrahub.database import InfrahubDatabase

RESOURCE_KEY = f"{RESOURCE_KEY_PREFIX}{COMPONENT_GIT_AGENT}:worker:{WORKER_IDENTITY}"
ACTIVE_KEY = f"workers:active:{COMPONENT_GIT_AGENT}:worker:{WORKER_IDENTITY}"
API_RESOURCE_KEY = f"{RESOURCE_KEY_PREFIX}{COMPONENT_API_SERVER}:worker:{WORKER_IDENTITY}"
COMMAND_ACTIVE_KEY = f"workers:command:active:{WORKER_IDENTITY}"


@dataclass
class AttributionCase:
    name: str
    keys: list[str]
    expected_component: str | None
    expected_active: bool


ATTRIBUTION_CASES = [
    AttributionCase(
        name="active_key_names_the_component",
        keys=["workers:active:git_agent:worker:w1", "workers:worker:w1"],
        expected_component=COMPONENT_GIT_AGENT,
        expected_active=True,
    ),
    AttributionCase(
        # A process that stopped heartbeating keeps its schema-hash key for a while,
        # which still says what it ran as, whatever the branch segment holds.
        name="schema_hash_key_attributes_an_exited_process",
        keys=["workers:schema_hash:branch:3f2a-branch:api_server:worker:w1", "workers:worker:w1"],
        expected_component=COMPONENT_API_SERVER,
        expected_active=False,
    ),
    AttributionCase(
        name="resource_key_names_the_component",
        keys=["workers:resources:api_server:worker:w1"],
        expected_component=COMPONENT_API_SERVER,
        expected_active=False,
    ),
    AttributionCase(
        name="presence_key_alone_leaves_the_process_unattributed",
        keys=["workers:worker:w1"],
        expected_component=None,
        expected_active=False,
    ),
    AttributionCase(
        name="an_unknown_component_name_is_not_taken_on_trust",
        keys=["workers:active:scheduler:worker:w1"],
        expected_component=None,
        expected_active=True,
    ),
]


@pytest.mark.parametrize("case", ATTRIBUTION_CASES, ids=[case.name for case in ATTRIBUTION_CASES])
def test_worker_is_attributed_to_the_component_its_keys_name(case: AttributionCase) -> None:
    worker = WorkerInfo(identity="w1")

    for key in case.keys:
        worker.add_key(key=key)

    assert worker.component == case.expected_component
    assert worker.active is case.expected_active


async def test_heartbeat_writes_liveness_and_no_resource_reading() -> None:
    cache = MemoryCache()

    await WorkerHeartbeatWriter(component_type=ComponentType.GIT_AGENT).write(cache=cache)

    assert set(cache.storage) == {ACTIVE_KEY, f"workers:worker:{WORKER_IDENTITY}"}


@dataclass
class ActiveWorkerCase:
    name: str
    keys: list[str]
    expected_active_worker_ids: set[str]


ACTIVE_WORKER_CASES = [
    ActiveWorkerCase(
        name="heartbeats_of_a_task_worker_and_of_an_api_server",
        keys=[
            "workers:active:git_agent:worker:w1",
            "workers:worker:w1",
            "workers:active:api_server:worker:w2",
            "workers:worker:w2",
        ],
        expected_active_worker_ids={"w1", "w2"},
    ),
    ActiveWorkerCase(name="no_key_of_a_worker", keys=[], expected_active_worker_ids=set()),
    ActiveWorkerCase(
        # The heartbeat key expires after 15 seconds, and the other keys of the worker stay for two hours.
        name="keys_that_a_stopped_worker_left_after_its_heartbeat_expired",
        keys=[
            "workers:worker:w1",
            "workers:schema_hash:branch:3f2a-branch:git_agent:worker:w1",
            "workers:resources:git_agent:worker:w1",
        ],
        expected_active_worker_ids=set(),
    ),
    ActiveWorkerCase(
        name="one_worker_with_a_heartbeat_beside_a_stopped_worker",
        keys=["workers:active:git_agent:worker:w1", "workers:worker:w1", "workers:worker:w2"],
        expected_active_worker_ids={"w1"},
    ),
]


@pytest.mark.parametrize("case", ACTIVE_WORKER_CASES, ids=[case.name for case in ACTIVE_WORKER_CASES])
async def test_heartbeat_reader_and_component_list_the_same_active_workers(
    case: ActiveWorkerCase, unconnected_db: InfrahubDatabase
) -> None:
    cache = MemoryCache()
    for key in case.keys:
        await cache.set(key=key, value="2026-01-01T00:00:00Z")
    component = InfrahubComponent(
        cache=cache, db=unconnected_db, message_bus=BusRecorder(), component_type=ComponentType.GIT_AGENT
    )

    assert await WorkerHeartbeatReader(cache=cache).list_active_worker_ids() == case.expected_active_worker_ids
    assert await component.list_active_worker_ids() == case.expected_active_worker_ids


async def test_heartbeat_reader_lists_the_worker_whose_heartbeat_was_written() -> None:
    cache = MemoryCache()
    reader = WorkerHeartbeatReader(cache=cache)
    assert await reader.list_active_worker_ids() == set()

    await WorkerHeartbeatWriter(component_type=ComponentType.GIT_AGENT).write(cache=cache)

    assert await reader.list_active_worker_ids() == {WORKER_IDENTITY}


async def test_heartbeat_of_a_command_makes_its_process_active_and_expires_15_seconds_after_the_last_write(
    unconnected_db: InfrahubDatabase,
) -> None:
    cache = MemoryCache()
    reader = WorkerHeartbeatReader(cache=cache)
    component = InfrahubComponent(
        cache=cache, db=unconnected_db, message_bus=BusRecorder(), component_type=ComponentType.GIT_AGENT
    )
    assert await reader.list_active_worker_ids() == set()

    await CommandHeartbeatWriter().write(cache=cache)

    assert await reader.list_active_worker_ids() == {WORKER_IDENTITY}
    assert await component.list_active_worker_ids() == {WORKER_IDENTITY}
    assert cache.expiries == {COMMAND_ACTIVE_KEY: KVTTL.FIFTEEN}


async def test_lists_of_workers_hold_no_command_that_wrote_a_heartbeat(unconnected_db: InfrahubDatabase) -> None:
    """A command stores no schema hash, so a list that held it would never show one schema hash for the active workers."""
    cache = MemoryCache()
    cache.storage.update(
        {
            "workers:active:git_agent:worker:w1": "2026-01-01T00:00:00Z",
            "workers:schema_hash:branch:branch-1:git_agent:worker:w1": "hash-of-branch-1",
        }
    )
    await CommandHeartbeatWriter().write(cache=cache)
    reader = WorkerHeartbeatReader(cache=cache)
    component = InfrahubComponent(
        cache=cache, db=unconnected_db, message_bus=BusRecorder(), component_type=ComponentType.GIT_AGENT
    )

    assert await reader.list_active_worker_ids() == {"w1", WORKER_IDENTITY}
    workers_of_each_list = [
        await reader.list_workers(),
        await reader.list_workers_with_schema_hash(branch="branch-1"),
        await component.list_workers(branch="branch-1", schema_hash=True),
    ]
    assert [[worker.to_dict() for worker in workers] for workers in workers_of_each_list] == [
        [{"id": "w1", "active": True, "schema_hash": None}],
        [{"id": "w1", "active": True, "schema_hash": "hash-of-branch-1"}],
        [{"id": "w1", "active": True, "schema_hash": "hash-of-branch-1"}],
    ]


async def test_heartbeat_reader_and_component_read_the_schema_hash_that_each_worker_stored_for_the_branch(
    unconnected_db: InfrahubDatabase,
) -> None:
    cache = MemoryCache()
    cache.storage.update(
        {
            "workers:active:git_agent:worker:w1": "2026-01-01T00:00:00Z",
            "workers:schema_hash:branch:branch-1:git_agent:worker:w1": "hash-of-branch-1",
            "workers:schema_hash:branch:branch-2:git_agent:worker:w1": "hash-of-branch-2",
            "workers:schema_hash:branch:branch-1:git_agent:worker:w2": "hash-of-a-stopped-worker",
        }
    )
    reader = WorkerHeartbeatReader(cache=cache)
    component = InfrahubComponent(
        cache=cache, db=unconnected_db, message_bus=BusRecorder(), component_type=ComponentType.GIT_AGENT
    )
    with_schema_hash = [
        {"id": "w1", "active": True, "schema_hash": "hash-of-branch-1"},
        {"id": "w2", "active": False, "schema_hash": None},
    ]
    without_schema_hash = [
        {"id": "w1", "active": True, "schema_hash": None},
        {"id": "w2", "active": False, "schema_hash": None},
    ]

    workers_of_each_list = [
        await reader.list_workers_with_schema_hash(branch="branch-1"),
        await component.list_workers(branch="branch-1", schema_hash=True),
        await reader.list_workers(),
        await component.list_workers(branch="branch-1", schema_hash=False),
    ]

    assert [[worker.to_dict() for worker in workers] for workers in workers_of_each_list] == [
        with_schema_hash,
        with_schema_hash,
        without_schema_hash,
        without_schema_hash,
    ]


THREAD_TEST_READING = WorkerResourceReading(
    processes_per_container=4, processor_available=4, processor_assigned=2, memory_total=8, memory_available=6
)


class ThreadRecordingProcessResources(ProcessResources):
    """A resource reader that records, for each read, whether it ran on the thread running the event loop."""

    def __init__(self, event_loop_thread_id: int) -> None:
        super().__init__(machine=FixedMachine(), processes_per_container=4)
        self.event_loop_thread_id = event_loop_thread_id
        self.reads_on_event_loop_thread: list[bool] = []

    def read(self) -> WorkerResourceReading:
        self.reads_on_event_loop_thread.append(threading.get_ident() == self.event_loop_thread_id)
        return THREAD_TEST_READING


async def refresh_at_startup(component: InfrahubComponent) -> None:
    await component.refresh_heartbeat()


async def refresh_on_schedule(component: InfrahubComponent) -> None:
    service = await InfrahubServices.new(component=component)
    await trigger_resource_refresh(service)


@dataclass
class ResourceRefreshCase:
    name: str
    refresh: Callable[[InfrahubComponent], Awaitable[None]]


RESOURCE_REFRESH_CASES = [
    ResourceRefreshCase(name="startup_heartbeat", refresh=refresh_at_startup),
    ResourceRefreshCase(name="recurring_schedule", refresh=refresh_on_schedule),
]


@pytest.mark.parametrize("case", RESOURCE_REFRESH_CASES, ids=[case.name for case in RESOURCE_REFRESH_CASES])
async def test_resource_reading_is_taken_off_the_event_loop_and_kept_for_two_hours(
    case: ResourceRefreshCase, unconnected_db: InfrahubDatabase
) -> None:
    """Reading the limit files and the machine's figures blocks, so it must never hold up requests and flows.

    The reading is kept for two hours, so a long task that keeps the main loop from reading again does not lose it.
    """
    cache = MemoryCache()
    process_resources = ThreadRecordingProcessResources(event_loop_thread_id=threading.get_ident())
    component = InfrahubComponent(
        cache=cache,
        db=unconnected_db,
        message_bus=BusRecorder(),
        component_type=ComponentType.API_SERVER,
        process_resources=process_resources,
    )

    await case.refresh(component)

    assert process_resources.reads_on_event_loop_thread == [False]
    assert WorkerResourceReading.model_validate_json(cache.storage[API_RESOURCE_KEY]) == THREAD_TEST_READING
    assert cache.expiries[API_RESOURCE_KEY] == KVTTL.TWO_HOURS


class ResourceWriteFailingCache(MemoryCache):
    """A cache that refuses to store a resource reading and stores everything else."""

    async def set(self, key: str, value: str, expires: int | None = None, not_exists: bool = False) -> bool | None:
        if key.startswith(RESOURCE_KEY_PREFIX):
            raise ConnectionError("resource write refused")
        return await super().set(key=key, value=value, expires=expires, not_exists=not_exists)


async def test_startup_publishes_liveness_before_storing_the_resource_reading(
    unconnected_db: InfrahubDatabase,
) -> None:
    cache = ResourceWriteFailingCache()
    component = InfrahubComponent(
        cache=cache,
        db=unconnected_db,
        message_bus=BusRecorder(),
        component_type=ComponentType.GIT_AGENT,
        process_resources=ThreadRecordingProcessResources(event_loop_thread_id=threading.get_ident()),
    )

    with pytest.raises(ConnectionError, match=r"^resource write refused$"):
        await component.refresh_heartbeat()

    assert set(cache.storage) == {ACTIVE_KEY, f"workers:worker:{WORKER_IDENTITY}"}


async def test_read_worker_resources_returns_only_the_given_workers(unconnected_db: InfrahubDatabase) -> None:
    """A stopped worker's reading stays in the cache for up to two hours, so it must not be returned."""
    cache = MemoryCache()
    live_reading = WorkerResourceReading(processes_per_container=4, processor_available=4)
    stopped_reading = WorkerResourceReading(processes_per_container=4, processor_available=8, memory_total=16)
    cache.storage[f"{RESOURCE_KEY_PREFIX}{COMPONENT_API_SERVER}:worker:live"] = live_reading.model_dump_json()
    cache.storage[f"{RESOURCE_KEY_PREFIX}{COMPONENT_API_SERVER}:worker:stopped"] = stopped_reading.model_dump_json()
    component = InfrahubComponent(
        cache=cache, db=unconnected_db, message_bus=BusRecorder(), component_type=ComponentType.GIT_AGENT
    )

    assert await component.read_worker_resources(worker_ids={"live"}) == {COMPONENT_API_SERVER: [live_reading]}


class AlwaysFailingProcessResources(ProcessResources):
    """A resource reader whose self-read always fails, to drive the retry path.

    It raises from the read itself, so the retries are tested without depending on which source
    makes the real reader fail.
    """

    def __init__(self) -> None:
        super().__init__(machine=FixedMachine(), processes_per_container=1)

    def read(self) -> WorkerResourceReading:
        raise OSError("resource read unavailable")


async def test_self_read_failure_after_retries_logs_and_keeps_the_last_reading(
    unconnected_db: InfrahubDatabase, caplog: pytest.LogCaptureFixture
) -> None:
    """A read that fails on every try leaves a warning naming the component and the error, and stores nothing."""
    cache = MemoryCache()
    last_reading = WorkerResourceReading(processes_per_container=1, processor_available=4).model_dump_json()
    cache.storage[RESOURCE_KEY] = last_reading
    component = InfrahubComponent(
        cache=cache,
        db=unconnected_db,
        message_bus=BusRecorder(),
        component_type=ComponentType.GIT_AGENT,
        process_resources=AlwaysFailingProcessResources(),
    )

    with caplog.at_level(logging.WARNING, logger="infrahub"):
        await component.refresh_resources()

    warnings = [record for record in caplog.records if WORKER_IDENTITY in record.getMessage()]
    assert [record.levelname for record in warnings] == ["WARNING"]
    assert "GIT_AGENT" in warnings[0].getMessage()
    assert "resource read unavailable" in warnings[0].getMessage()
    assert cache.storage[RESOURCE_KEY] == last_reading
