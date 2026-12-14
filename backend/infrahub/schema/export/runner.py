from __future__ import annotations

import asyncio
import contextvars
import functools
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING

from infrahub.schema.export.exporter import SchemaExporter, copy_core_schema_baseline

if TYPE_CHECKING:
    from infrahub.core.registry import Registry
    from infrahub.schema.export.models import SchemaExportDocument, SchemaExportMode

SCHEMA_EXPORT_MAX_CONCURRENT = 2
"""Schema exports one API worker runs at the same time; further requests wait for a free slot."""

SCHEMA_EXPORT_THREAD_NAME_PREFIX = "schema-export"


class SchemaExportRunner:
    """Runs schema exports in a thread pool of its own, and copies the branch schema only once an export has a slot.

    `max_concurrent` must equal the number of threads of `executor`, so an export that takes a slot finds a free thread.
    A cancelled request cannot stop an export that has started, so its slot stays taken until the export ends.
    An export whose request is cancelled while it waits for a slot never runs.
    """

    def __init__(
        self, exporter: SchemaExporter, schema_registry: Registry, executor: ThreadPoolExecutor, max_concurrent: int
    ) -> None:
        self._exporter = exporter
        self._schema_registry = schema_registry
        self._executor = executor
        self._slots = asyncio.Semaphore(max_concurrent)
        self._waiting: set[asyncio.Task[object]] = set()

    async def export(
        self, branch_name: str, mode: SchemaExportMode, namespaces: list[str] | None
    ) -> SchemaExportDocument:
        """Return the export of the branch schema, built in a thread of the pool.

        Raises:
            SchemaNamespaceNotFoundError: When a namespace in `namespaces` does not exist on the branch, or is a
                restricted namespace.

        """
        await self._take_slot()
        try:
            # The export runs in a thread for seconds, so it reads a copy whose cache a schema refresh cannot purge.
            schema_branch = self._schema_registry.schema.get_schema_branch(name=branch_name).duplicate_with_own_cache(
                name=branch_name
            )
            context = contextvars.copy_context()
            export = asyncio.get_running_loop().run_in_executor(
                self._executor,
                functools.partial(
                    context.run, self._exporter.export, schema_branch=schema_branch, mode=mode, namespaces=namespaces
                ),
            )
        except BaseException:
            self._slots.release()
            raise
        export.add_done_callback(self._release_slot)
        # A cancelled request cannot stop the thread, so the slot stays taken until the export itself ends.
        return await asyncio.shield(export)

    async def _take_slot(self) -> None:
        waiting = asyncio.current_task()
        if waiting is None:
            await self._slots.acquire()
            return
        self._waiting.add(waiting)
        try:
            await self._slots.acquire()
        finally:
            self._waiting.discard(waiting)

    def _release_slot(self, _: asyncio.Future[SchemaExportDocument]) -> None:
        self._slots.release()

    def shutdown(self) -> None:
        """Stop the pool without waiting for running exports, and cancel the requests that wait for a slot."""
        self._executor.shutdown(wait=False, cancel_futures=True)
        for waiting in list(self._waiting):
            waiting.cancel()


def build_schema_export_runner(schema_registry: Registry) -> SchemaExportRunner:
    return SchemaExportRunner(
        exporter=SchemaExporter(baseline_factory=copy_core_schema_baseline),
        schema_registry=schema_registry,
        executor=ThreadPoolExecutor(
            max_workers=SCHEMA_EXPORT_MAX_CONCURRENT, thread_name_prefix=SCHEMA_EXPORT_THREAD_NAME_PREFIX
        ),
        max_concurrent=SCHEMA_EXPORT_MAX_CONCURRENT,
    )
