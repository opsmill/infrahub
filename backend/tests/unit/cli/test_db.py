from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from typer.testing import CliRunner

from infrahub.cli import app
from infrahub.cli import db as cli_db
from infrahub.core.root import Root
from tests.unit.cli.helpers import PENDING_MIGRATION, CloseRecordingDatabase

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.migrations.shared import BaseMigration
    from infrahub.database import InfrahubDatabase


class RecordingMigrationRunner:
    """Stands in for the migration run, keeping the migrations of each call and returning a fixed outcome."""

    def __init__(self, succeeds: bool) -> None:
        self.succeeds = succeeds
        self.migrations_received: list[list[BaseMigration]] = []

    async def __call__(self, migrations: Sequence[BaseMigration], **kwargs: object) -> bool:
        self.migrations_received.append(list(migrations))
        return self.succeeds


@pytest.fixture
def migrate_command_with_a_pending_migration(
    monkeypatch: pytest.MonkeyPatch, cli_databases: list[CloseRecordingDatabase]
) -> list[CloseRecordingDatabase]:
    """Replace the graph version read of the command so that one migration is pending.

    Returns the databases the command opens.
    """

    async def get_root_node(db: InfrahubDatabase) -> Root:
        return Root(graph_version=PENDING_MIGRATION.minimum_version, default_branch="main")

    async def detect_migration_to_run(
        current_graph_version: int, migration_number: int | str | None = None
    ) -> list[BaseMigration]:
        return [PENDING_MIGRATION]

    monkeypatch.setattr(cli_db, "get_root_node", get_root_node)
    monkeypatch.setattr(cli_db, "detect_migration_to_run", detect_migration_to_run)
    return cli_databases


@pytest.mark.parametrize(
    "arguments",
    [
        pytest.param(["db", "migrate", "infrahub.toml"], id="default"),
        pytest.param(["db", "migrate", "--verbose", "infrahub.toml"], id="verbose"),
    ],
)
def test_migrate_command_exits_with_an_error_when_a_migration_fails(
    arguments: list[str],
    monkeypatch: pytest.MonkeyPatch,
    migrate_command_with_a_pending_migration: list[CloseRecordingDatabase],
) -> None:
    migration_runner = RecordingMigrationRunner(succeeds=False)
    monkeypatch.setattr(cli_db, "migrate_database", migration_runner)

    result = CliRunner().invoke(app, arguments)

    assert result.exit_code == 1
    assert isinstance(result.exception, SystemExit)
    assert migration_runner.migrations_received == [[PENDING_MIGRATION]]
    assert [database.closed for database in migrate_command_with_a_pending_migration] == [True]


def test_migrate_command_exits_without_an_error_when_the_migrations_succeed(
    monkeypatch: pytest.MonkeyPatch, migrate_command_with_a_pending_migration: list[CloseRecordingDatabase]
) -> None:
    migration_runner = RecordingMigrationRunner(succeeds=True)
    monkeypatch.setattr(cli_db, "migrate_database", migration_runner)

    result = CliRunner().invoke(app, ["db", "migrate", "infrahub.toml"])

    assert result.exit_code == 0
    assert result.exception is None
    assert migration_runner.migrations_received == [[PENDING_MIGRATION]]
    assert [database.closed for database in migrate_command_with_a_pending_migration] == [True]
