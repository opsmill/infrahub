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
"""Schema exports one API worker runs at the same time; further requests wait for a free thread."""

SCHEMA_EXPORT_THREAD_NAME_PREFIX = "schema-export"


class SchemaExportRunner:
    """Runs schema exports in a thread pool of its own, which limits how many run at the same time.

    A cancelled request cannot stop an export that has started, so its thread stays taken until the export ends.
    An export whose request is cancelled while it waits for a thread never runs.
    """

    def __init__(self, exporter: SchemaExporter, schema_registry: Registry, executor: ThreadPoolExecutor) -> None:
        self._exporter = exporter
        self._schema_registry = schema_registry
        self._executor = executor

    async def export(
        self, branch_name: str, mode: SchemaExportMode, namespaces: list[str] | None
    ) -> SchemaExportDocument:
        """Return the export of the branch schema, built in a thread of the pool.

        Raises:
            SchemaNamespaceNotFoundError: When a namespace in `namespaces` does not exist on the branch, or is a
                restricted namespace.

        """
        # The export runs in a thread for seconds, so it reads a copy whose cache a schema refresh cannot purge.
        schema_branch = self._schema_registry.schema.get_schema_branch(name=branch_name).duplicate_with_own_cache(
            name=branch_name
        )
        context = contextvars.copy_context()
        return await asyncio.get_running_loop().run_in_executor(
            self._executor,
            functools.partial(
                context.run, self._exporter.export, schema_branch=schema_branch, mode=mode, namespaces=namespaces
            ),
        )

    def shutdown(self) -> None:
        """Stop the pool without waiting for running exports, and drop the exports that wait for a thread."""
        self._executor.shutdown(wait=False, cancel_futures=True)


def build_schema_export_runner(schema_registry: Registry) -> SchemaExportRunner:
    return SchemaExportRunner(
        exporter=SchemaExporter(baseline_factory=copy_core_schema_baseline),
        schema_registry=schema_registry,
        executor=ThreadPoolExecutor(
            max_workers=SCHEMA_EXPORT_MAX_CONCURRENT, thread_name_prefix=SCHEMA_EXPORT_THREAD_NAME_PREFIX
        ),
    )
