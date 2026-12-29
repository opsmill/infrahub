"""A worker component for tests that call worker flows directly."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

from infrahub.components import ComponentType
from infrahub.log import get_logger
from infrahub.services.component import CommandHeartbeatWriter, InfrahubComponent
from infrahub.services.heartbeat import FIRST_BEAT_TIMEOUT_SECONDS, HEARTBEAT_INTERVAL_SECONDS, WorkerHeartbeat
from infrahub.workers.dependencies import build_component
from tests.adapters.message_bus import BusRecorder
from tests.helpers.dependency_override import override_dependency

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from fast_depends import Provider

    from infrahub.database import InfrahubDatabase
    from infrahub.services.adapters.cache import InfrahubCache


async def build_worker_component(*, db: InfrahubDatabase, cache: InfrahubCache) -> InfrahubComponent:
    """A task-worker component whose heartbeat is already recorded in ``cache``.

    Without it a flow waiting for the schema finds no worker and burns the whole timeout.
    """
    component = InfrahubComponent(cache=cache, db=db, message_bus=BusRecorder(), component_type=ComponentType.GIT_AGENT)
    await component.refresh_heartbeat()
    return component


def build_command_heartbeat(
    *,
    cache: InfrahubCache,
    interval_seconds: float = HEARTBEAT_INTERVAL_SECONDS,
    first_beat_timeout_seconds: float = FIRST_BEAT_TIMEOUT_SECONDS,
) -> WorkerHeartbeat:
    """The heartbeat of a command, which writes in ``cache`` and opens no connection of its own."""

    async def cache_factory() -> InfrahubCache:
        return cache

    return WorkerHeartbeat(
        writer=CommandHeartbeatWriter(),
        cache_factory=cache_factory,
        log=get_logger(),
        interval_seconds=interval_seconds,
        first_beat_timeout_seconds=first_beat_timeout_seconds,
    )


@asynccontextmanager
async def override_worker_component(
    *, db: InfrahubDatabase, cache: InfrahubCache, dependency_provider: Provider
) -> AsyncGenerator[InfrahubComponent]:
    """Give each flow that runs in the block a task-worker component whose heartbeat is recorded in ``cache``.

    A flow that reads which workers are active resolves the component of its process, and a test process has none.
    The component that was resolved before the block is resolved again after it.
    """
    component = await build_worker_component(db=db, cache=cache)
    with override_dependency(build_component, lambda: component, dependency_provider=dependency_provider):
        yield component
