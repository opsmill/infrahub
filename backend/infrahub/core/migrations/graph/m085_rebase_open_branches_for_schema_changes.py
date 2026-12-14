from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.migrations.shared import ArbitraryMigration, MigrationInput, MigrationResult
from infrahub.core.schema_change.constants import SCHEMA_CHANGE_RECORDS_GRAPH_VERSION

if TYPE_CHECKING:
    from infrahub.database import InfrahubDatabase


class Migration085(ArbitraryMigration):
    """Raise the graph version without changing the graph.

    An upgrade asks for the rebase of every open branch whose graph version is lower, and that rebase stores the
    schema changes of the branch.
    """

    name: str = f"{SCHEMA_CHANGE_RECORDS_GRAPH_VERSION:03d}_rebase_open_branches_for_schema_changes"
    description: str = "Ask for the rebase of every open branch, which stores the schema changes of the branch"
    minimum_version: int = SCHEMA_CHANGE_RECORDS_GRAPH_VERSION - 1

    async def validate_migration(self, db: InfrahubDatabase) -> MigrationResult:  # noqa: ARG002
        return MigrationResult()

    async def execute(self, migration_input: MigrationInput) -> MigrationResult:  # noqa: ARG002
        return MigrationResult()
