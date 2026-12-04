from __future__ import annotations

import re
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest
import typer

from infrahub.cli import upgrade
from infrahub.cli.db import CoreSchemaStatus
from infrahub.cli.upgrade import _print_license_section, _upgrade_check, _upgrade_execute, console
from infrahub.core.schema_change.factory import build_schema_candidate_builder
from infrahub.license.models import AcceptedValue, LicenseState, LicenseStatus
from infrahub.license.service import LicenseServiceCommunity
from tests.adapters.license import FailingLicenseService, RecordingLicenseService
from tests.helpers.log import infrahub_log_payloads

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Callable, Coroutine

    from infrahub.database import InfrahubDatabase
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
            service=RecordingLicenseService(
                status=LicenseStatus(state=LicenseState.AGREEMENT_ACCEPTED, accepted=AcceptedValue.YES),
                allows_start=False,
            ),
            section=(
                "License agreement: not accepted in the settings of this command "
                "The API servers and task workers do not start until INFRAHUB_LICENSE_AGREEMENT is set to an "
                "accepted value."
            ),
            status_reads=[],
        ),
        LicenseSectionCase(
            name="agreement_accepted",
            service=RecordingLicenseService(
                status=LicenseStatus(state=LicenseState.AGREEMENT_ACCEPTED, accepted=AcceptedValue.YES)
            ),
            section="License agreement: accepted (yes) in the settings of this command",
            status_reads=[None],
        ),
        LicenseSectionCase(
            name="evaluation",
            service=RecordingLicenseService(
                status=LicenseStatus(
                    state=LicenseState.EVALUATION,
                    accepted=AcceptedValue.EVAL,
                    evaluation_starts_at=STARTED_AT,
                    evaluation_ends_at=ENDS_AT,
                    days_remaining=12,
                )
            ),
            section=(
                "License agreement: accepted (eval) in the settings of this command "
                "Evaluation ends on 2026-07-01, 12 days left."
            ),
            status_reads=[None],
        ),
        LicenseSectionCase(
            name="evaluation_ended",
            service=RecordingLicenseService(
                status=LicenseStatus(
                    state=LicenseState.EVALUATION_ENDED,
                    accepted=AcceptedValue.EVAL,
                    evaluation_starts_at=STARTED_AT,
                    evaluation_ends_at=ENDS_AT,
                    days_since_end=4,
                )
            ),
            section=(
                "License agreement: accepted (eval) in the settings of this command "
                "Evaluation ended on 2026-07-01, 4 days ago. Every user views a banner."
            ),
            status_reads=[None],
        ),
        LicenseSectionCase(
            name="failing_service",
            service=FailingLicenseService(),
            section="License: the state could not be determined. Check the logs.",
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
    """Returns a status whose details are removed after construction, so the report cannot be built from it."""

    def __init__(self) -> None:
        status = LicenseStatus(state=LicenseState.AGREEMENT_ACCEPTED, accepted=AcceptedValue.YES)
        # The constructor rejects a state without its details, so the defect is planted after construction.
        object.__setattr__(status, "accepted", None)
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
