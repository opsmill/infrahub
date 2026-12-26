from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from functools import partial
from typing import TYPE_CHECKING

from tests.helpers.failing_migration import replaced_migration

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Sequence

    from infrahub.core.branch import Branch
    from infrahub.core.migrations.query import MigrationBaseQuery
    from infrahub.core.migrations.shared import MigrationInput, MigrationResult, SchemaMigration

PAUSED_MIGRATION_DEADLINE_SECONDS = 60
"""How long the test waits for the migration to start, and the migration for the end of the test."""


@dataclass(frozen=True)
class MigrationPause:
    """The two points at which a migration and the test that pauses it wait for each other."""

    is_reached: asyncio.Event = field(default_factory=asyncio.Event)
    is_released: asyncio.Event = field(default_factory=asyncio.Event)

    async def wait_until_reached(self) -> None:
        await asyncio.wait_for(self.is_reached.wait(), timeout=PAUSED_MIGRATION_DEADLINE_SECONDS)


def migration_that_waits(migration_class: type[SchemaMigration], pause: MigrationPause) -> type[SchemaMigration]:
    """Return a migration that waits for the end of the pause, then does what `migration_class` does."""

    class MigrationThatWaits(migration_class):  # ty: ignore[unsupported-base]
        async def execute(
            self,
            migration_input: MigrationInput,
            branch: Branch,
            queries: Sequence[type[MigrationBaseQuery]] | None = None,
        ) -> MigrationResult:
            pause.is_reached.set()
            await asyncio.wait_for(pause.is_released.wait(), timeout=PAUSED_MIGRATION_DEADLINE_SECONDS)
            return await super().execute(migration_input=migration_input, branch=branch, queries=queries)

    return MigrationThatWaits


@asynccontextmanager
async def paused_migration(*, migration_name: str) -> AsyncGenerator[MigrationPause]:
    """Hold each migration of this name that starts in this process, before its first write, until the block ends."""
    pause = MigrationPause()
    with replaced_migration(migration_name=migration_name, replace=partial(migration_that_waits, pause=pause)):
        try:
            yield pause
        finally:
            pause.is_released.set()
