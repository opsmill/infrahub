from __future__ import annotations

from infrahub.core.migrations.graph.m085_rebase_open_branches_for_schema_changes import Migration085
from infrahub.core.migrations.shared import MigrationInput, MigrationResult
from tests.helpers.unusable_database import UnusableDatabase


async def test_migration_085_succeeds_without_using_the_database() -> None:
    db = UnusableDatabase()
    migration = Migration085.init()

    results = [
        await migration.execute(migration_input=MigrationInput(db=db)),
        await migration.validate_migration(db=db),
    ]

    assert results == [MigrationResult(), MigrationResult()]
