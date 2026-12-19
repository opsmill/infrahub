from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from infrahub.core.migrations.schema.tasks import build_schema_migration, get_migration_node_schemas
from infrahub.core.migrations.shared import MigrationInput
from infrahub.core.schema_change.protocols import MigrationCounter

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.branch import Branch
    from infrahub.core.migrations.query.selection import MigrationKindCount
    from infrahub.core.migrations.shared import SchemaMigration
    from infrahub.core.models import SchemaUpdateMigrationInfo
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.timestamp import Timestamp
    from infrahub.database import InfrahubDatabase


class MigrationImpactCounter(MigrationCounter):
    """Counts the nodes that each migration of a schema update would change on a branch, and the values it would delete."""

    def __init__(self, database: InfrahubDatabase, concurrency: int) -> None:
        """Build the counter.

        Args:
            database: The database that each count opens a read-only session of its own from.
            concurrency: How many migrations are counted at the same time.

        Raises:
            ValueError: When `concurrency` is lower than 1, or when `database` is a transaction, whose writes a
                session of its own would not read.

        """
        if concurrency < 1:
            raise ValueError(f"The migrations are counted at least one at a time, not {concurrency}")
        if database.is_transaction:
            raise ValueError("The migrations are counted on sessions of their own, not inside a transaction")
        self.database = database
        self.concurrency = concurrency

    async def count(
        self,
        *,
        branch: Branch,
        previous_schema: SchemaBranch,
        new_schema: SchemaBranch,
        migrations: Sequence[SchemaUpdateMigrationInfo],
        at: Timestamp,
        scopes: Sequence[frozenset[str] | None] | None = None,
    ) -> list[tuple[MigrationKindCount, ...]]:
        """Return, for each migration in the order given, one entry for each kind that has a node it would change.

        Every migration is counted on the nodes as they are at `at`, before any migration of the update runs, so a
        migration that selects nodes by a kind or a name that an earlier migration of the same update writes is
        counted before that write. Nothing is written.

        Args:
            previous_schema: The schema of the branch before the update.
            new_schema: The schema of the branch after the update.
            scopes: Node IDs in migration order. A missing scope counts every node, an empty scope counts none.

        Raises:
            ValueError: When no migration class has the name of a migration, or when `previous_schema` does not hold
                the kind of one.
            ExceptionGroup: When a count raises; the counts that still run are cancelled.

        """
        built = [
            (self._build(migration=migration, previous_schema=previous_schema, new_schema=new_schema), node_ids)
            for migration, node_ids in zip(
                migrations, scopes if scopes is not None else [None] * len(migrations), strict=True
            )
        ]
        semaphore = asyncio.Semaphore(self.concurrency)

        async def count_one(
            migration: SchemaMigration, node_ids: frozenset[str] | None
        ) -> tuple[MigrationKindCount, ...]:
            async with semaphore, self.database.start_session(read_only=True) as session:
                return await migration.count_changes(
                    migration_input=MigrationInput(db=session, at=at, new_schema_branch=new_schema, node_ids=node_ids),
                    branch=branch,
                )

        async with asyncio.TaskGroup() as task_group:
            tasks = [
                task_group.create_task(count_one(migration=migration, node_ids=node_ids))
                for migration, node_ids in built
            ]
        return [task.result() for task in tasks]

    def _build(
        self, migration: SchemaUpdateMigrationInfo, previous_schema: SchemaBranch, new_schema: SchemaBranch
    ) -> SchemaMigration:
        schemas = get_migration_node_schemas(
            schema_path=migration.path, previous_schema=previous_schema, new_schema=new_schema
        )
        return build_schema_migration(
            migration_name=migration.migration_name,
            schema_path=migration.path,
            new_node_schema=schemas.new_node_schema,
            previous_node_schema=schemas.previous_node_schema,
            derived_schemas=schemas.derived_schemas,
        )
