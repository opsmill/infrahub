from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Protocol

from infrahub_sdk.batch import InfrahubBatch

if TYPE_CHECKING:
    import logging
    from collections.abc import Sequence

    from prefect.logging.loggers import LoggingAdapter

    from infrahub.core.migrations.schema.models import SchemaApplyMigrationData, SchemaMigrationPathResponseData
    from infrahub.core.migrations.schema.node_scope import MigrationNodeScope
    from infrahub.core.migrations.schema.scheduler import MigrationScheduler, PositionedMigration
    from infrahub.core.models import SchemaUpdateMigrationInfo
    from infrahub.core.schema_change.migration_recorder import MigrationRecorder


class SchemaPathMigrator(Protocol):
    async def migrate(
        self, migration: SchemaUpdateMigrationInfo, data: SchemaApplyMigrationData, node_ids: list[str] | None
    ) -> SchemaMigrationPathResponseData:
        """Apply one migration, on the nodes of the scope in `node_ids`, or with no scope when it is `None`."""
        ...


class NodeScopeResolver(Protocol):
    async def resolve(self, *, scope: MigrationNodeScope) -> list[str]:
        """Return the UUIDs of the nodes of the scope."""
        ...


class SchemaMigrationRunner:
    """Run the migrations of one schema application in the order of their schedule, and report each one."""

    def __init__(
        self,
        scheduler: MigrationScheduler,
        migrator: SchemaPathMigrator,
        recorder: MigrationRecorder,
        scope_resolver: NodeScopeResolver,
        max_concurrent_groups: int,
        log: logging.Logger | LoggingAdapter,
    ) -> None:
        self.scheduler = scheduler
        self.migrator = migrator
        self.recorder = recorder
        self.scope_resolver = scope_resolver
        self.max_concurrent_groups = max_concurrent_groups
        self.log = log

    async def run(self, data: SchemaApplyMigrationData) -> list[str]:
        """Run the phases one after another, and stop after the first phase that reports an error."""
        if not data.migrations:
            return []

        schedule = self.scheduler.schedule(
            migrations=data.migrations, previous_schema=data.previous_schema, new_schema=data.new_schema
        )
        await self.recorder.register(migrations=[positioned.migration for positioned in schedule.migrations])
        node_ids = await self.scope_resolver.resolve(scope=data.node_scope) if data.node_scope is not None else None

        for scheduled_phase in schedule.phases:
            # the groups of a failed phase stop starting migrations, and the run waits for them, so nothing writes after it returns
            stop = asyncio.Event()
            batch = InfrahubBatch(max_concurrent_execution=self.max_concurrent_groups, return_exceptions=True)
            for group in scheduled_phase.groups:
                batch.add(task=self._run_group, group=group, data=data, node_ids=node_ids, stop=stop)

            error_messages: list[str] = []
            exceptions: list[Exception] = []
            async for _, outcome in batch.execute():
                if isinstance(outcome, Exception):
                    exceptions.append(outcome)
                else:
                    error_messages.extend(outcome)

            if exceptions:
                raise exceptions[0]
            if error_messages:
                self.log.warning(
                    f"Migrations of phase {scheduled_phase.phase.value} reported errors, skipping the remaining phases"
                )
                return error_messages

        return []

    async def _run_group(
        self,
        group: Sequence[PositionedMigration],
        data: SchemaApplyMigrationData,
        node_ids: list[str] | None,
        stop: asyncio.Event,
    ) -> list[str]:
        for positioned in group:
            if stop.is_set():
                return []
            self.log.info(
                f"Preparing migration for {positioned.migration.migration_name!r} ({positioned.migration.routing_key})"
            )
            try:
                await self.recorder.migration_started(position=positioned.position)
                result = await self.migrator.migrate(migration=positioned.migration, data=data, node_ids=node_ids)
                await self.recorder.migration_ended(position=positioned.position, result=result)
            except BaseException:
                # a cancellation or an error from the recorder stops the other groups too
                stop.set()
                raise
            if result.errors:
                stop.set()
                return result.errors
        return []
