from __future__ import annotations

import logging
import re
from typing import TYPE_CHECKING

import pytest
from neo4j import AsyncGraphDatabase
from typer.testing import CliRunner

from infrahub import config
from infrahub.cli import app, upgrade
from infrahub.cli.context import CliContext
from infrahub.core.migrations.graph import get_migration_by_number
from infrahub.core.root import Root
from infrahub.database import InfrahubDatabase

if TYPE_CHECKING:
    from collections.abc import Generator

    from infrahub.core.migrations.shared import BaseMigration

ANSI_STYLE = re.compile(r"\x1b\[[0-9;]*m")
LOG_TIMES = re.compile(r"^\[\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\]", re.MULTILINE)

# Loggers whose level the upgrade command sets for the whole process.
UPGRADE_COMMAND_LOGGERS = ("infrahub", "neo4j", "prefect")

PENDING_MIGRATION = get_migration_by_number(1)


def _printed_words(printed: str) -> str:
    return " ".join(LOG_TIMES.sub("", ANSI_STYLE.sub("", printed)).split())


class CloseRecordingDatabase(InfrahubDatabase):
    closed = False

    async def close(self) -> None:
        self.closed = True
        await super().close()


@pytest.fixture
def upgrade_command_with_a_failing_migration(
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[list[CloseRecordingDatabase]]:
    """Replace the settings load and the database setup of the command, and restore the state the command changes.

    Yields the databases the command opens.
    """
    opened_databases: list[CloseRecordingDatabase] = []

    async def init_db(retry: int) -> InfrahubDatabase:
        # The command runs in its own event loop, so the driver is built there; it never connects.
        database = CloseRecordingDatabase(
            driver=AsyncGraphDatabase.driver("bolt://127.0.0.1:9", auth=("neo4j", "unused"))
        )
        opened_databases.append(database)
        return database

    async def initialize_registry(db: InfrahubDatabase) -> None:
        return None

    async def validate_prerequisites(db: InfrahubDatabase) -> bool:
        return True

    async def get_root_node(db: InfrahubDatabase) -> Root:
        return Root(graph_version=PENDING_MIGRATION.minimum_version, default_branch="main")

    async def detect_migration_to_run(current_graph_version: int) -> list[BaseMigration]:
        return [PENDING_MIGRATION]

    async def migrate_database(**kwargs: object) -> bool:
        return False

    monkeypatch.setattr(config, "load_and_exit", lambda **_: None)
    monkeypatch.setattr(CliContext, "init_db", staticmethod(init_db))
    monkeypatch.setattr(upgrade, "initialize_registry", initialize_registry)
    monkeypatch.setattr(upgrade, "initialize_lock", lambda: None)
    monkeypatch.setattr(upgrade, "build_component_registry", lambda: None)
    monkeypatch.setattr(upgrade, "validate_prerequisites", validate_prerequisites)
    monkeypatch.setattr(upgrade, "get_root_node", get_root_node)
    monkeypatch.setattr(upgrade, "detect_migration_to_run", detect_migration_to_run)
    monkeypatch.setattr(upgrade, "migrate_database", migrate_database)
    monkeypatch.setenv("PREFECT_SERVER_ANALYTICS_ENABLED", "true")
    saved_levels = {name: logging.getLogger(name).level for name in UPGRADE_COMMAND_LOGGERS}
    yield opened_databases
    for name, level in saved_levels.items():
        logging.getLogger(name).setLevel(level)


@pytest.mark.parametrize(
    "arguments",
    [
        pytest.param(["upgrade", "infrahub.toml"], id="default"),
        pytest.param(["upgrade", "--verbose", "infrahub.toml"], id="verbose"),
    ],
)
def test_upgrade_command_exits_with_an_error_when_a_migration_fails(
    arguments: list[str], upgrade_command_with_a_failing_migration: list[CloseRecordingDatabase]
) -> None:
    result = CliRunner().invoke(app, arguments)

    assert result.exit_code == 1
    assert isinstance(result.exception, SystemExit)
    assert _printed_words(result.stdout) == (
        "Step 1/6: Database migrations Upgrade cancelled due to migration failure. FAILED"
    )
    assert [database.closed for database in upgrade_command_with_a_failing_migration] == [True]
