from __future__ import annotations

import asyncio
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING, Any

import pytest
import structlog

from infrahub import __version__
from infrahub.core.registry import Registry
from infrahub.core.schema.manager import SchemaManager
from infrahub.exceptions import SchemaNamespaceNotFoundError
from infrahub.schema.export.exporter import SchemaExporter, copy_core_schema_baseline
from infrahub.schema.export.models import SCHEMA_FILE_FORMAT_VERSION, SchemaExportDocument, SchemaExportMode
from infrahub.schema.export.runner import SchemaExportRunner

if TYPE_CHECKING:
    from collections.abc import Iterator

    from infrahub.core.schema.schema_branch import SchemaBranch

BRANCH_NAME = "main"
THREAD_WAIT_SECONDS = 10
"""Bound on each wait for an export thread, so a regression fails the test instead of hanging it."""

NOT_STARTED_WAIT_SECONDS = 0.2
"""Time a test gives an export that must wait for a thread to start anyway; a correct runner never starts it."""

ONE_THREAD = 1

EMPTY_DOCUMENT = SchemaExportDocument(
    version=SCHEMA_FILE_FORMAT_VERSION, infrahub_version=__version__, generics=[], nodes=[]
)


class GatedSchemaExporter(SchemaExporter):
    """An exporter whose exports wait in their thread, in the order they start, until the test opens their gate."""

    def __init__(self, exports: int) -> None:
        super().__init__(baseline_factory=copy_core_schema_baseline)
        self.started = [threading.Event() for _ in range(exports)]
        self.finish = [threading.Event() for _ in range(exports)]
        self.modes: list[SchemaExportMode] = []
        self._lock = threading.Lock()

    def export(
        self, schema_branch: SchemaBranch, mode: SchemaExportMode, namespaces: list[str] | None
    ) -> SchemaExportDocument:
        with self._lock:
            index = len(self.modes)
            self.modes.append(mode)
        self.started[index].set()
        self.finish[index].wait(timeout=THREAD_WAIT_SECONDS)
        return EMPTY_DOCUMENT


class LogContextRecordingExporter(SchemaExporter):
    def __init__(self) -> None:
        super().__init__(baseline_factory=copy_core_schema_baseline)
        self.log_context: dict[str, Any] = {}

    def export(
        self, schema_branch: SchemaBranch, mode: SchemaExportMode, namespaces: list[str] | None
    ) -> SchemaExportDocument:
        self.log_context = structlog.contextvars.get_contextvars()
        return EMPTY_DOCUMENT


@pytest.fixture(scope="module")
def schema_registry() -> Registry:
    manager = SchemaManager()
    manager.set_schema_branch(name=BRANCH_NAME, schema=copy_core_schema_baseline(BRANCH_NAME))
    schema_registry = Registry()
    schema_registry.schema = manager
    return schema_registry


class BranchReadCountingSchemaManager(SchemaManager):
    def __init__(self) -> None:
        super().__init__()
        self.branch_reads = 0

    def get_schema_branch(self, name: str) -> SchemaBranch:
        self.branch_reads += 1
        return super().get_schema_branch(name=name)


@pytest.fixture
def branch_read_counting_manager() -> BranchReadCountingSchemaManager:
    manager = BranchReadCountingSchemaManager()
    manager.set_schema_branch(name=BRANCH_NAME, schema=copy_core_schema_baseline(BRANCH_NAME))
    return manager


@pytest.fixture
def one_thread() -> Iterator[ThreadPoolExecutor]:
    executor = ThreadPoolExecutor(max_workers=ONE_THREAD)
    yield executor
    executor.shutdown(wait=True, cancel_futures=True)


async def _wait_until_started(event: threading.Event) -> None:
    assert await asyncio.to_thread(event.wait, THREAD_WAIT_SECONDS)


async def _assert_not_started(event: threading.Event) -> None:
    assert not await asyncio.to_thread(event.wait, NOT_STARTED_WAIT_SECONDS)


async def test_runner_starts_an_export_only_when_a_thread_is_free(
    schema_registry: Registry, one_thread: ThreadPoolExecutor
) -> None:
    exporter = GatedSchemaExporter(exports=2)
    runner = SchemaExportRunner(
        exporter=exporter, schema_registry=schema_registry, executor=one_thread, max_concurrent=ONE_THREAD
    )

    first = asyncio.create_task(runner.export(branch_name=BRANCH_NAME, mode=SchemaExportMode.FULL, namespaces=None))
    await _wait_until_started(exporter.started[0])
    second = asyncio.create_task(runner.export(branch_name=BRANCH_NAME, mode=SchemaExportMode.BRIEF, namespaces=None))
    await _assert_not_started(exporter.started[1])
    assert exporter.modes == [SchemaExportMode.FULL]

    exporter.finish[0].set()
    assert await first == EMPTY_DOCUMENT
    await _wait_until_started(exporter.started[1])
    exporter.finish[1].set()
    assert await second == EMPTY_DOCUMENT
    assert exporter.modes == [SchemaExportMode.FULL, SchemaExportMode.BRIEF]


async def test_runner_reads_the_branch_schema_only_for_an_export_that_has_a_slot(
    branch_read_counting_manager: BranchReadCountingSchemaManager, one_thread: ThreadPoolExecutor
) -> None:
    schema_registry = Registry()
    schema_registry.schema = branch_read_counting_manager
    exporter = GatedSchemaExporter(exports=2)
    runner = SchemaExportRunner(
        exporter=exporter, schema_registry=schema_registry, executor=one_thread, max_concurrent=ONE_THREAD
    )

    first = asyncio.create_task(runner.export(branch_name=BRANCH_NAME, mode=SchemaExportMode.FULL, namespaces=None))
    await _wait_until_started(exporter.started[0])
    second = asyncio.create_task(runner.export(branch_name=BRANCH_NAME, mode=SchemaExportMode.BRIEF, namespaces=None))
    await _assert_not_started(exporter.started[1])
    assert branch_read_counting_manager.branch_reads == 1

    exporter.finish[0].set()
    assert await first == EMPTY_DOCUMENT
    await _wait_until_started(exporter.started[1])
    assert branch_read_counting_manager.branch_reads == 2
    exporter.finish[1].set()
    assert await second == EMPTY_DOCUMENT


async def test_runner_keeps_the_thread_of_a_cancelled_export_until_the_export_ends(
    schema_registry: Registry, one_thread: ThreadPoolExecutor
) -> None:
    exporter = GatedSchemaExporter(exports=2)
    runner = SchemaExportRunner(
        exporter=exporter, schema_registry=schema_registry, executor=one_thread, max_concurrent=ONE_THREAD
    )

    cancelled = asyncio.create_task(runner.export(branch_name=BRANCH_NAME, mode=SchemaExportMode.FULL, namespaces=None))
    await _wait_until_started(exporter.started[0])
    cancelled.cancel()
    with pytest.raises(asyncio.CancelledError):
        await cancelled
    waiting = asyncio.create_task(runner.export(branch_name=BRANCH_NAME, mode=SchemaExportMode.BRIEF, namespaces=None))
    await _assert_not_started(exporter.started[1])
    assert exporter.modes == [SchemaExportMode.FULL]

    exporter.finish[0].set()
    await _wait_until_started(exporter.started[1])
    exporter.finish[1].set()
    assert await waiting == EMPTY_DOCUMENT
    assert exporter.modes == [SchemaExportMode.FULL, SchemaExportMode.BRIEF]


async def test_runner_never_starts_an_export_cancelled_while_it_waits_for_a_thread(
    schema_registry: Registry, one_thread: ThreadPoolExecutor
) -> None:
    exporter = GatedSchemaExporter(exports=2)
    runner = SchemaExportRunner(
        exporter=exporter, schema_registry=schema_registry, executor=one_thread, max_concurrent=ONE_THREAD
    )

    running = asyncio.create_task(runner.export(branch_name=BRANCH_NAME, mode=SchemaExportMode.FULL, namespaces=None))
    await _wait_until_started(exporter.started[0])
    queued = asyncio.create_task(runner.export(branch_name=BRANCH_NAME, mode=SchemaExportMode.BRIEF, namespaces=None))
    await asyncio.sleep(0)
    queued.cancel()
    with pytest.raises(asyncio.CancelledError):
        await queued

    exporter.finish[0].set()
    assert await running == EMPTY_DOCUMENT
    later = asyncio.create_task(runner.export(branch_name=BRANCH_NAME, mode=SchemaExportMode.FULL, namespaces=None))
    await _wait_until_started(exporter.started[1])
    exporter.finish[1].set()
    assert await later == EMPTY_DOCUMENT
    assert exporter.modes == [SchemaExportMode.FULL, SchemaExportMode.FULL]


async def test_runner_shutdown_lets_the_running_export_end_and_drops_the_waiting_ones(
    schema_registry: Registry, one_thread: ThreadPoolExecutor
) -> None:
    exporter = GatedSchemaExporter(exports=2)
    runner = SchemaExportRunner(
        exporter=exporter, schema_registry=schema_registry, executor=one_thread, max_concurrent=ONE_THREAD
    )

    running = asyncio.create_task(runner.export(branch_name=BRANCH_NAME, mode=SchemaExportMode.FULL, namespaces=None))
    await _wait_until_started(exporter.started[0])
    waiting = asyncio.create_task(runner.export(branch_name=BRANCH_NAME, mode=SchemaExportMode.BRIEF, namespaces=None))
    await asyncio.sleep(0)

    runner.shutdown()
    with pytest.raises(asyncio.CancelledError):
        await waiting
    exporter.finish[0].set()

    assert await running == EMPTY_DOCUMENT
    assert exporter.modes == [SchemaExportMode.FULL]


async def test_runner_raises_the_error_of_the_export(schema_registry: Registry, one_thread: ThreadPoolExecutor) -> None:
    runner = SchemaExportRunner(
        exporter=SchemaExporter(baseline_factory=copy_core_schema_baseline),
        schema_registry=schema_registry,
        executor=one_thread,
        max_concurrent=ONE_THREAD,
    )

    with pytest.raises(
        SchemaNamespaceNotFoundError, match=r"^The namespace 'Core' is reserved for Infrahub and cannot be exported$"
    ):
        await runner.export(branch_name=BRANCH_NAME, mode=SchemaExportMode.BRIEF, namespaces=["Core"])


async def test_runner_gives_the_export_thread_the_log_context_of_the_request(
    schema_registry: Registry, one_thread: ThreadPoolExecutor
) -> None:
    exporter = LogContextRecordingExporter()
    runner = SchemaExportRunner(
        exporter=exporter, schema_registry=schema_registry, executor=one_thread, max_concurrent=ONE_THREAD
    )

    with structlog.contextvars.bound_contextvars(request_id="export-request"):
        await runner.export(branch_name=BRANCH_NAME, mode=SchemaExportMode.BRIEF, namespaces=None)

    assert exporter.log_context == {"request_id": "export-request"}
