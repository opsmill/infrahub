from __future__ import annotations

import logging
import re
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest
import typer
from neo4j import AsyncGraphDatabase
from typer.testing import CliRunner

from infrahub import config
from infrahub.cli import app, upgrade
from infrahub.cli.context import CliContext
from infrahub.cli.db import CoreSchemaStatus
from infrahub.cli.upgrade import _print_license_section, _upgrade_check, _upgrade_execute, console
from infrahub.core.root import Root
from infrahub.core.schema_change.factory import build_schema_candidate_builder
from infrahub.database import InfrahubDatabase
from infrahub.license.models import LicenseStatus, LicenseValidity
from infrahub.license.service import LicenseServiceCommunity
from tests.adapters.license import FailingLicenseService, RecordingLicenseService
from tests.helpers.log import infrahub_log_payloads

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Callable, Coroutine, Generator

    from infrahub.license.service import LicenseService

ANSI_STYLE = re.compile(r"\x1b\[[0-9;]*m")
LOG_TIMES = re.compile(r"^\[\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\]", re.MULTILINE)

CHECK_OUTPUT_BEFORE_LICENSE = (
    "Infrahub Upgrade Check Database: Reachable: yes Database migrations: Up to date, nothing to do "
    "Core schema: Up to date, nothing to do Branches: No branches need rebase"
)
CHECK_OUTPUT_CLOSING_LINE = "Run 'infrahub upgrade' to apply all changes."
EXECUTE_OUTPUT_BEFORE_LICENSE = (
    "Step 1/6: Database migrations Step 2/6: Internal schema Internal schema initialized "
    "Step 3/6: Core schema Step 4/6: Internal objects Step 5/6: Task manager Task manager configured "
    "Step 6/6: Branch rebase Found 0 branches that need to be rebased Upgrade complete SUCCESS"
)

STARTED_AT = datetime(2026, 6, 1, 9, 30, tzinfo=UTC)
ENDS_AT = datetime(2026, 7, 1, 9, 30, tzinfo=UTC)


@dataclass
class LicenseSectionCase:
    name: str
    service: LicenseService
    section: str
    """What the section prints, with the log time, styling and line wrapping removed."""

    status_reads: list[datetime | None] | None = field(default=None)
    """The status reads a recording service receives; ``None`` for a service that records nothing."""


def _license_section_cases() -> list[LicenseSectionCase]:
    """Build fresh services per test, since a recording service keeps the reads it receives."""
    return [
        LicenseSectionCase(name="community_default", service=LicenseServiceCommunity(), section=""),
        LicenseSectionCase(
            name="start_refused",
            service=RecordingLicenseService(status=LicenseStatus(status=LicenseValidity.VALID), allows_start=False),
            section=(
                "License agreement: not accepted in the settings of this command "
                "The API servers and task workers do not start until INFRAHUB_LICENSE_AGREEMENT is set to an "
                "accepted value."
            ),
            status_reads=[],
        ),
        LicenseSectionCase(
            name="status_without_a_label",
            service=RecordingLicenseService(status=LicenseStatus(status=LicenseValidity.VALID)),
            section="License: valid",
            status_reads=[None],
        ),
        LicenseSectionCase(
            name="label_with_a_period",
            service=RecordingLicenseService(
                status=LicenseStatus(
                    status=LicenseValidity.INVALID, label="Evaluation ended", starts_at=STARTED_AT, ends_at=ENDS_AT
                )
            ),
            section=(f"License: Evaluation ended Starts at {STARTED_AT.isoformat()} Ends at {ENDS_AT.isoformat()}"),
            status_reads=[None],
        ),
        LicenseSectionCase(
            name="failing_service",
            service=FailingLicenseService(),
            section="License: the status could not be determined. Check the logs.",
        ),
    ]


LICENSE_SECTION_CASE_NAMES = [test_case.name for test_case in _license_section_cases()]


@pytest.fixture(params=LICENSE_SECTION_CASE_NAMES)
def license_section_case(request: pytest.FixtureRequest) -> LicenseSectionCase:
    return next(test_case for test_case in _license_section_cases() if test_case.name == request.param)


def _printed_words(printed: str) -> str:
    return " ".join(LOG_TIMES.sub("", ANSI_STYLE.sub("", printed)).split())


def _with_section(before: str, section: str, after: str = "") -> str:
    return " ".join(part for part in (before, section, after) if part)


def _returning[T](value: T) -> Callable[..., Coroutine[None, None, T]]:
    async def step(*args: object, **kwargs: object) -> T:
        return value

    return step


@asynccontextmanager
async def _task_manager_client(*args: object, **kwargs: object) -> AsyncIterator[None]:
    yield None


@pytest.fixture
def upgrade_steps_with_nothing_to_do(monkeypatch: pytest.MonkeyPatch) -> None:
    """Replace the database and task manager steps, which the license section does not depend on."""
    steps: list[tuple[str, object]] = [
        ("detect_migration_to_run", []),
        ("migrate_database", True),
        ("initialize_internal_schema", None),
        ("update_core_schema", None),
        ("check_core_schema_diff", CoreSchemaStatus.UP_TO_DATE),
        ("upgrade_menu", None),
        ("upgrade_permissions", None),
        ("setup_blocks", None),
        ("setup_worker_pools", None),
        ("setup_deployments", None),
        ("trigger_configure_all", None),
        ("mark_branches_needing_rebase", []),
        ("get_branches_needing_rebase", []),
    ]
    for name, value in steps:
        monkeypatch.setattr(upgrade, name, _returning(value))
    monkeypatch.setattr(upgrade, "get_client", _task_manager_client)


@pytest.fixture
def prompts(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Record every confirmation prompt, answering no, so a test can assert that none was shown."""
    shown: list[str] = []

    def record_prompt(text: str, *args: object, **kwargs: object) -> bool:
        shown.append(text)
        return False

    monkeypatch.setattr(typer, "confirm", record_prompt)
    return shown


def _assert_status_reads(test_case: LicenseSectionCase) -> None:
    if isinstance(test_case.service, RecordingLicenseService):
        assert test_case.service.requested_at == test_case.status_reads


@pytest.mark.usefixtures("upgrade_steps_with_nothing_to_do")
async def test_upgrade_check_prints_the_license_section_before_the_closing_line(
    license_section_case: LicenseSectionCase, unconnected_db: InfrahubDatabase, prompts: list[str]
) -> None:
    with console.capture() as capture:
        await _upgrade_check(
            db=unconnected_db,
            root_node_graph_version=1,
            candidate_builder=build_schema_candidate_builder(),
            license_service=license_section_case.service,
        )

    assert _printed_words(capture.get()) == _with_section(
        before=CHECK_OUTPUT_BEFORE_LICENSE, section=license_section_case.section, after=CHECK_OUTPUT_CLOSING_LINE
    )
    assert prompts == []
    _assert_status_reads(test_case=license_section_case)


@pytest.mark.usefixtures("upgrade_steps_with_nothing_to_do")
async def test_upgrade_prints_the_license_section_after_the_upgrade_completes(
    license_section_case: LicenseSectionCase, unconnected_db: InfrahubDatabase, prompts: list[str]
) -> None:
    with console.capture() as capture:
        await _upgrade_execute(
            db=unconnected_db, root_node_graph_version=1, license_service=license_section_case.service
        )

    assert _printed_words(capture.get()) == _with_section(
        before=EXECUTE_OUTPUT_BEFORE_LICENSE, section=license_section_case.section
    )
    assert prompts == []
    _assert_status_reads(test_case=license_section_case)


class UnreportableStatusLicenseService(RecordingLicenseService):
    """Returns a status whose value is replaced after construction, so the report cannot be built from it."""

    def __init__(self) -> None:
        status = LicenseStatus(status=LicenseValidity.VALID)
        # The constructor rejects an unknown status, so the defect is planted after construction.
        object.__setattr__(status, "status", "not-a-status")
        super().__init__(status=status)


async def test_license_section_that_cannot_be_built_is_logged_and_skipped(
    unconnected_db: InfrahubDatabase, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level("INFO", logger="infrahub"), console.capture() as capture:
        await _print_license_section(service=UnreportableStatusLicenseService(), db=unconnected_db)

    assert not capture.get()
    assert [(payload["level"], payload["event"], payload["exc_info"]) for payload in infrahub_log_payloads(caplog)] == [
        ("error", "The license section of the upgrade output could not be built; skipping it", True)
    ]


# Loggers whose level the upgrade command sets for the whole process.
UPGRADE_COMMAND_LOGGERS = ("infrahub", "neo4j", "prefect")


@pytest.fixture
def upgrade_command_with_nothing_to_do(
    monkeypatch: pytest.MonkeyPatch, upgrade_steps_with_nothing_to_do: None
) -> Generator[None]:
    """Replace the settings load and the database setup of the command, and restore the state the command changes."""

    async def init_db(retry: int) -> InfrahubDatabase:
        # The command runs in its own event loop, so the driver is built there; it never connects.
        return InfrahubDatabase(driver=AsyncGraphDatabase.driver("bolt://127.0.0.1:9", auth=("neo4j", "unused")))

    async def validate_prerequisites(db: InfrahubDatabase) -> bool:
        return True

    async def get_root_node(db: InfrahubDatabase) -> Root:
        return Root(graph_version=1, default_branch="main")

    monkeypatch.setattr(config, "load_and_exit", lambda **_: None)
    monkeypatch.setattr(CliContext, "init_db", staticmethod(init_db))
    monkeypatch.setattr(upgrade, "initialize_registry", _returning(None))
    monkeypatch.setattr(upgrade, "initialize_lock", lambda: None)
    monkeypatch.setattr(upgrade, "build_component_registry", lambda: None)
    monkeypatch.setattr(upgrade, "validate_prerequisites", validate_prerequisites)
    monkeypatch.setattr(upgrade, "get_root_node", get_root_node)
    monkeypatch.setenv("PREFECT_SERVER_ANALYTICS_ENABLED", "true")
    saved_levels = {name: logging.getLogger(name).level for name in UPGRADE_COMMAND_LOGGERS}
    yield
    for name, level in saved_levels.items():
        logging.getLogger(name).setLevel(level)


@pytest.mark.usefixtures("upgrade_command_with_nothing_to_do")
def test_upgrade_check_command_exits_with_zero_whatever_the_license_reports(
    license_section_case: LicenseSectionCase, monkeypatch: pytest.MonkeyPatch, prompts: list[str]
) -> None:
    monkeypatch.setattr(upgrade, "get_license_service", lambda: license_section_case.service)

    result = CliRunner().invoke(app, ["upgrade", "--check", "infrahub.toml"])

    assert result.exception is None
    assert result.exit_code == 0
    assert _printed_words(result.stdout) == _with_section(
        before=CHECK_OUTPUT_BEFORE_LICENSE, section=license_section_case.section, after=CHECK_OUTPUT_CLOSING_LINE
    )
    assert prompts == []
