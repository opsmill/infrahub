from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from typer.testing import CliRunner

from infrahub.cli import app, upgrade
from infrahub.cli.upgrade import build_rebase_heartbeat
from infrahub.core.root import Root
from infrahub.worker import WORKER_IDENTITY
from tests.adapters.cache import MemoryCache
from tests.unit.cli.helpers import PENDING_MIGRATION, CloseRecordingDatabase, printed_words

if TYPE_CHECKING:
    from infrahub.core.migrations.shared import BaseMigration
    from infrahub.database import InfrahubDatabase


@pytest.fixture
def upgrade_command_with_a_failing_migration(
    monkeypatch: pytest.MonkeyPatch, cli_databases: list[CloseRecordingDatabase]
) -> list[CloseRecordingDatabase]:
    """Replace the setup steps of the command and make its pending migration fail.

    Returns the databases the command opens.
    """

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

    monkeypatch.setattr(upgrade, "initialize_registry", initialize_registry)
    monkeypatch.setattr(upgrade, "initialize_lock", lambda: None)
    monkeypatch.setattr(upgrade, "build_component_registry", lambda: None)
    monkeypatch.setattr(upgrade, "validate_prerequisites", validate_prerequisites)
    monkeypatch.setattr(upgrade, "get_root_node", get_root_node)
    monkeypatch.setattr(upgrade, "detect_migration_to_run", detect_migration_to_run)
    monkeypatch.setattr(upgrade, "migrate_database", migrate_database)
    monkeypatch.setenv("PREFECT_SERVER_ANALYTICS_ENABLED", "true")
    return cli_databases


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
    assert printed_words(result.stdout) == (
        "Step 1/7: Database migrations Upgrade cancelled due to migration failure. FAILED"
    )
    assert [database.closed for database in upgrade_command_with_a_failing_migration] == [True]


async def test_heartbeat_of_the_upgrade_command_writes_the_key_of_a_command_and_waits_15_seconds_for_its_first_write() -> (
    None
):
    cache = MemoryCache()
    heartbeat = build_rebase_heartbeat()

    await heartbeat.writer.write(cache=cache)

    assert cache.expiries == {f"workers:command:active:{WORKER_IDENTITY}": 15}
    assert heartbeat.first_beat_timeout_seconds == 15
