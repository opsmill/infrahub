from __future__ import annotations

import asyncio
import re
from typing import TYPE_CHECKING, Any, override

from attr import Factory, dataclass

from infrahub.components import ComponentType
from infrahub.core.constants import GLOBAL_BRANCH_NAME
from infrahub.core.registry import registry
from infrahub.core.timestamp import Timestamp
from infrahub.log import get_logger
from infrahub.message_bus.types import KVTTL
from infrahub.services.heartbeat import HEARTBEAT_EXPIRY
from infrahub.services.protocols import HeartbeatWriter, WorkerLiveness
from infrahub.telemetry.resources import (
    RESOURCE_READ_FAILURES,
    ProcessResources,
    PsutilMachine,
    WorkerResourceReading,
)
from infrahub.worker import WORKER_IDENTITY

if TYPE_CHECKING:
    from infrahub.database import InfrahubDatabase
    from infrahub.services import InfrahubCache
    from infrahub.services.adapters.message_bus import InfrahubMessageBus

# Each key that a process writes about itself starts with this prefix, so one pattern finds the keys of every process.
PROCESS_KEY_PREFIX = "workers:"
PROCESS_KEY_PATTERN = f"{PROCESS_KEY_PREFIX}*"

PRIMARY_API_SERVER = "workers:primary:api_server"
WORKER_MATCH = re.compile(r":worker:([^:]+)")

# The key of a command has no ":worker:" part, so the lists of workers and their schema hashes leave the command out.
COMMAND_HEARTBEAT_KEY_PREFIX = f"{PROCESS_KEY_PREFIX}command:active:"
COMMAND_HEARTBEAT_MATCH = re.compile(re.escape(COMMAND_HEARTBEAT_KEY_PREFIX) + r"([^:]+)$")

# Writing, finding and parsing the resource keys all start from this prefix, so the three cannot drift apart.
RESOURCE_KEY_PREFIX = "workers:resources:"
RESOURCE_KEY_MATCH = re.compile(re.escape(RESOURCE_KEY_PREFIX) + r"([^:]+):worker:([^:]+)$")

# The component names written into the cache keys, which tell API server processes from task workers.
COMPONENT_API_SERVER = "api_server"
COMPONENT_GIT_AGENT = "git_agent"
_KNOWN_COMPONENTS = frozenset({COMPONENT_API_SERVER, COMPONENT_GIT_AGENT})

# Every key that names a component puts the name just before ":worker:", whatever comes earlier in the key.
WORKER_COMPONENT_MATCH = re.compile(r":([^:]+):worker:[^:]+$")

# A read can fail for a moment, so it is tried a few times before giving up.
RESOURCE_READ_MAX_ATTEMPTS = 3

log = get_logger()


def get_component_names(component_type: ComponentType) -> list[str]:
    """Return the component labels a worker of this type reports under in the cache."""
    names = []
    if component_type == ComponentType.API_SERVER:
        names.append(COMPONENT_API_SERVER)
    elif component_type == ComponentType.GIT_AGENT:
        names.append(COMPONENT_GIT_AGENT)
    return names


async def _set_primary_api_server(cache: InfrahubCache) -> None:
    result = await cache.set(key=PRIMARY_API_SERVER, value=WORKER_IDENTITY, expires=KVTTL.FIFTEEN, not_exists=True)
    if result:
        log.info("api_worker promoted to primary", worker_id=WORKER_IDENTITY)
    else:
        log.debug("Primary node already set")
        primary_id = await cache.get(key=PRIMARY_API_SERVER)
        if primary_id == WORKER_IDENTITY:
            log.debug("Primary node set but same as ours, refreshing lifetime")
            await cache.set(key=PRIMARY_API_SERVER, value=WORKER_IDENTITY, expires=KVTTL.FIFTEEN)


@dataclass
class InfrahubComponent:
    cache: InfrahubCache
    db: InfrahubDatabase
    message_bus: InfrahubMessageBus
    component_type: ComponentType
    process_resources: ProcessResources = Factory(
        lambda: ProcessResources(machine=PsutilMachine(), processes_per_container=1)
    )

    @classmethod
    async def new(
        cls,
        cache: InfrahubCache,
        db: InfrahubDatabase,
        message_bus: InfrahubMessageBus,
        component_type: ComponentType,
        process_resources: ProcessResources,
    ) -> InfrahubComponent:
        component = cls(
            cache=cache,
            db=db,
            message_bus=message_bus,
            component_type=component_type,
            process_resources=process_resources,
        )
        await component.refresh_heartbeat()
        return component

    @property
    def component_names(self) -> list[str]:
        return get_component_names(self.component_type)

    async def is_primary_gunicorn_worker(self) -> bool:
        primary_identity = await self.cache.get(PRIMARY_API_SERVER)
        return primary_identity == WORKER_IDENTITY

    async def list_workers(self, branch: str, schema_hash: bool) -> list[WorkerInfo]:
        reader = WorkerHeartbeatReader(cache=self.cache)
        if schema_hash:
            return await reader.list_workers_with_schema_hash(branch=branch)
        return await reader.list_workers()

    async def list_active_worker_ids(self) -> set[str]:
        """Return the ids of the processes that currently report an active heartbeat: the workers, and a command.

        Liveness is global: the active set is the same for every branch, so this takes no branch.
        """
        return await WorkerHeartbeatReader(cache=self.cache).list_active_worker_ids()

    async def refresh_schema_hash(self, branches: list[str] | None = None) -> None:
        branches = branches or list(registry.branch.keys())
        async with self.db.start_session(read_only=True) as safe_db:
            for branch in branches:
                if branch == GLOBAL_BRANCH_NAME:
                    continue
                schema_branch = registry.schema.get_schema_branch(name=branch)
                hash_value = schema_branch.get_hash()

                # Use branch name if we cannot find branch id in cache
                branch_id: str | None = None
                if branch_obj := await registry.get_branch(branch=branch, db=safe_db):
                    branch_id = str(branch_obj.uuid)

                if not branch_id:
                    branch_id = branch

                for component in self.component_names:
                    await self.cache.set(
                        key=f"workers:schema_hash:branch:{branch_id}:{component}:worker:{WORKER_IDENTITY}",
                        value=hash_value,
                        expires=KVTTL.TWO_HOURS,
                    )

    async def refresh_heartbeat(self) -> None:
        """Publish this worker's liveness once, through the main-loop cache connection.

        The recurring refresh runs on the ``WorkerHeartbeat`` thread; this is for the one-off writes
        at startup, before that thread exists. The worker's CPU and memory figures are stored after
        its liveness, so a failure to store them cannot hide a live worker.
        """
        await WorkerHeartbeatWriter(component_type=self.component_type).write(cache=self.cache)
        await self.refresh_resources()

    async def refresh_resources(self) -> None:
        """Read this process's CPU and memory figures on a separate thread and store them for the daily report.

        Reading the limit files and the machine's figures waits on the operating system, so it runs
        off the main loop, where it would hold up requests and flows. The reading is kept for two
        hours, so a long task that keeps the main loop from reading again does not lose it; the
        report uses only the readings of workers that are still alive.
        """
        reading = await asyncio.to_thread(self._read_own_resources)
        if reading is None:
            return
        for component in self.component_names:
            await self.cache.set(
                key=f"{RESOURCE_KEY_PREFIX}{component}:worker:{WORKER_IDENTITY}",
                value=reading.model_dump_json(),
                expires=KVTTL.TWO_HOURS,
            )

    def _read_own_resources(self) -> WorkerResourceReading | None:
        """Read this process's CPU and memory figures, trying again if the read fails.

        If every try fails, a warning names the component and the error, so a worker
        that stops reporting leaves a trace in the log, and ``None`` is returned so the
        last stored reading is kept.
        """
        last_error: Exception | None = None
        for _ in range(RESOURCE_READ_MAX_ATTEMPTS):
            try:
                return self.process_resources.read()
            except RESOURCE_READ_FAILURES as exc:
                last_error = exc

        log.warning(
            "Unable to read process resource allocation for telemetry; keeping the last stored reading",
            component_type=self.component_type.name,
            worker_id=WORKER_IDENTITY,
            error=str(last_error),
        )
        return None

    async def read_worker_resources(self, worker_ids: set[str]) -> dict[str, list[WorkerResourceReading]]:
        """Return the latest CPU and memory reading of each of ``worker_ids``, grouped by component, skipping damaged ones.

        A stopped worker's reading stays in the cache for up to two hours, so only the
        readings of the given workers are returned.
        """
        keys = await self.cache.list_keys(filter_pattern=f"{RESOURCE_KEY_PREFIX}*")
        values = await self.cache.get_values(keys=keys)

        grouped: dict[str, list[WorkerResourceReading]] = {}
        for key, value in zip(keys, values, strict=False):
            if value is None:
                continue
            match = RESOURCE_KEY_MATCH.search(key)
            if not match or match.group(2) not in worker_ids:
                continue
            try:
                reading = WorkerResourceReading.model_validate_json(value)
            except ValueError:
                continue
            grouped.setdefault(match.group(1), []).append(reading)
        return grouped


class WorkerHeartbeatWriter(HeartbeatWriter):
    """Writes the heartbeat of an API server or of a task worker.

    A write sets the ``workers:active:*`` key whose expiry defines the set of the active workers, keeps the
    election of the primary API server alive, and refreshes the ``workers:worker:*`` presence key, which stays for
    two hours.
    """

    def __init__(self, component_type: ComponentType) -> None:
        self.component_type = component_type

    @override
    async def write(self, cache: InfrahubCache) -> None:
        for component in get_component_names(self.component_type):
            await cache.set(
                key=f"workers:active:{component}:worker:{WORKER_IDENTITY}",
                value=Timestamp().to_string(),
                expires=HEARTBEAT_EXPIRY,
            )
        if self.component_type == ComponentType.API_SERVER:
            await _set_primary_api_server(cache=cache)
        await cache.set(key=f"workers:worker:{WORKER_IDENTITY}", value=Timestamp().to_string(), expires=KVTTL.TWO_HOURS)


class CommandHeartbeatWriter(HeartbeatWriter):
    """Writes the heartbeat of a command that holds locks while workers run.

    The key tells the workers that the holder of these locks runs. The command stores no schema hash and serves no
    request, so its key differs from the key of a worker, and no list of workers holds the command.
    """

    @override
    async def write(self, cache: InfrahubCache) -> None:
        await cache.set(
            key=f"{COMMAND_HEARTBEAT_KEY_PREFIX}{WORKER_IDENTITY}",
            value=Timestamp().to_string(),
            expires=HEARTBEAT_EXPIRY,
        )


class WorkerHeartbeatReader(WorkerLiveness):
    """Reads the keys that each process writes about itself in the cache, which tell which processes are active.

    A process that has no worker component can use the reader, because it needs the cache only.
    """

    def __init__(self, cache: InfrahubCache) -> None:
        self.cache = cache

    async def list_workers(self) -> list[WorkerInfo]:
        """Return each worker that has a key in the cache, active or not, without its schema hash.

        A command that writes a heartbeat is not a worker, so the list leaves it out.
        """
        keys = await self.cache.list_keys(filter_pattern=PROCESS_KEY_PATTERN)
        return list(self._group_by_worker(keys=keys).values())

    async def list_workers_with_schema_hash(self, branch: str) -> list[WorkerInfo]:
        """Return each worker that has a key in the cache, active or not, with the schema hash that it stored for the branch.

        A command that writes a heartbeat is not a worker, so the list leaves it out.

        Args:
            branch: The ID of the branch whose schema hash is read for each worker, or the name of the branch when it
                has no ID.

        """
        keys = await self.cache.list_keys(filter_pattern=PROCESS_KEY_PATTERN)
        workers = self._group_by_worker(keys=keys)
        schema_hash_keys = [key for key in keys if f":schema_hash:branch:{branch}" in key]
        values = await self.cache.get_values(keys=schema_hash_keys)
        for key, value in zip(schema_hash_keys, values, strict=False):
            if match := WORKER_MATCH.search(key):
                workers[match.group(1)].add_value(key=key, value=value)
        return list(workers.values())

    @override
    async def list_active_worker_ids(self) -> set[str]:
        keys = await self.cache.list_keys(filter_pattern=PROCESS_KEY_PATTERN)
        worker_ids = {worker.id for worker in self._group_by_worker(keys=keys).values() if worker.active}
        command_ids = {match.group(1) for key in keys if (match := COMMAND_HEARTBEAT_MATCH.match(key))}
        return worker_ids | command_ids

    def _group_by_worker(self, keys: list[str]) -> dict[str, WorkerInfo]:
        workers: dict[str, WorkerInfo] = {}
        for key in keys:
            if match := WORKER_MATCH.search(key):
                identity = match.group(1)
                if identity not in workers:
                    workers[identity] = WorkerInfo(identity=identity)
                workers[identity].add_key(key=key)
        return workers


class WorkerInfo:
    def __init__(self, identity: str) -> None:
        self.id = identity
        self.active = False
        self._schema_hash: str | None = None
        # None when only an exited process's presence key is left.
        self.component: str | None = None

    @property
    def schema_hash(self) -> str | None:
        """Return schema hash provided that the worker is active."""
        if self.active:
            return self._schema_hash

        return None

    def add_key(self, key: str) -> None:
        if "workers:active:" in key:
            self.active = True
        if (match := WORKER_COMPONENT_MATCH.search(key)) and match.group(1) in _KNOWN_COMPONENTS:
            self.component = match.group(1)

    def add_value(self, key: str, value: str | None = None) -> None:
        if ":schema_hash:" in key:
            self._schema_hash = value

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "active": self.active, "schema_hash": self.schema_hash}
