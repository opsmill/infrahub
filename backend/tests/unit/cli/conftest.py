from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import pytest
from neo4j import AsyncGraphDatabase

from infrahub import config
from infrahub.cli.context import CliContext
from tests.unit.cli.helpers import CloseRecordingDatabase

if TYPE_CHECKING:
    from collections.abc import Generator

    from infrahub.database import InfrahubDatabase

# Loggers whose level the database commands set for the whole process.
COMMAND_LOGGERS = ("infrahub", "neo4j", "prefect")


@pytest.fixture
def cli_databases(monkeypatch: pytest.MonkeyPatch) -> Generator[list[CloseRecordingDatabase]]:
    """Replace the settings load and the database connection of a command, and restore the logger levels it sets.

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

    monkeypatch.setattr(config, "load_and_exit", lambda **_: None)
    monkeypatch.setattr(CliContext, "init_db", staticmethod(init_db))
    saved_levels = {name: logging.getLogger(name).level for name in COMMAND_LOGGERS}
    yield opened_databases
    for name, level in saved_levels.items():
        logging.getLogger(name).setLevel(level)
