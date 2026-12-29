from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, override

import pytest
import typer

from infrahub.cli.db import trigger_rebase_branches
from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.graph import GRAPH_VERSION
from infrahub.core.migrations.exceptions import MigrationFailureError
from infrahub.core.rebase.errors import RebaseEndedByAnotherWorkerError, RebaseRolledBackError
from infrahub.core.registry import registry
from infrahub.core.schema.manager import SchemaManager
from infrahub.exceptions import RebaseNotEndedError, RebaseRefusedError
from infrahub.worker import WORKER_IDENTITY
from tests.adapters.cache import MemoryCache, UnreachableCache
from tests.helpers.component import build_command_heartbeat
from tests.unit.cli.helpers import printed_words

if TYPE_CHECKING:
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

BRANCH_NAME = "branch-1"
NEXT_BRANCH_NAME = "branch-2"
REPORT_OF_THE_NEXT_BRANCH = "Ignoring branch rebase and migrations for 'branch-2' (ID: None), it is already up-to-date"
HEARTBEAT_INTERVAL_SECONDS = 0.05
ERROR_TEXT = "The rebase failed on purpose"


class FailingSchemaManager(SchemaManager):
    """A schema manager that raises the given error when the upgrade loads the schema of a branch to rebase it."""

    def __init__(self, error: Exception) -> None:
        super().__init__()
        self.error = error

    @override
    async def load_schema(self, db: InfrahubDatabase, branch: Branch | str | None = None) -> SchemaBranch:
        raise self.error


@dataclass(frozen=True)
class FailedRebaseCase:
    name: str
    error: Exception


@dataclass(frozen=True)
class UnexpectedErrorCase(FailedRebaseCase):
    printed_error: str
    """What the last line of the printed traceback says."""


REBASES_THAT_LEAVE_THE_BRANCH_UNCHANGED = [
    FailedRebaseCase(name="refused", error=RebaseRefusedError(ERROR_TEXT)),
    FailedRebaseCase(name="rolled_back", error=RebaseRolledBackError(ERROR_TEXT)),
]
REBASES_THAT_EXIT_WITH_AN_ERROR = [
    UnexpectedErrorCase(
        name="not_ended",
        error=RebaseNotEndedError(ERROR_TEXT),
        printed_error=f"RebaseNotEndedError: {ERROR_TEXT}",
    ),
    UnexpectedErrorCase(
        name="ended_by_another_worker",
        error=RebaseEndedByAnotherWorkerError(ERROR_TEXT),
        printed_error=f"RebaseEndedByAnotherWorkerError: {ERROR_TEXT}",
    ),
    UnexpectedErrorCase(
        name="graph_migration_after_the_rebase",
        error=MigrationFailureError(errors=[ERROR_TEXT, "The second node could not be migrated"]),
        printed_error=f"MigrationFailureError: {ERROR_TEXT}; The second node could not be migrated",
    ),
    UnexpectedErrorCase(
        name="unexpected_error", error=RuntimeError(ERROR_TEXT), printed_error=f"RuntimeError: {ERROR_TEXT}"
    ),
]


def build_branches_to_rebase() -> list[Branch]:
    """Return a branch that the upgrade rebases, then one that is already at the current graph version."""
    return [
        Branch(name=BRANCH_NAME, status=BranchStatus.NEED_UPGRADE_REBASE, graph_version=GRAPH_VERSION - 1),
        Branch(name=NEXT_BRANCH_NAME, graph_version=GRAPH_VERSION),
    ]


async def test_rebase_of_an_upgrade_rebases_no_branch_and_exits_with_an_error_when_no_heartbeat_is_written(
    unconnected_db: InfrahubDatabase, capsys: pytest.CaptureFixture[str]
) -> None:
    branch = Branch(name=BRANCH_NAME, status=BranchStatus.NEED_UPGRADE_REBASE, graph_version=GRAPH_VERSION - 1)
    heartbeat = build_command_heartbeat(
        cache=UnreachableCache(), interval_seconds=HEARTBEAT_INTERVAL_SECONDS, first_beat_timeout_seconds=0.1
    )

    with pytest.raises(typer.Exit, match=r"^1$") as exit_info:
        await trigger_rebase_branches(db=unconnected_db, branches=[branch], heartbeat=heartbeat)

    assert exit_info.value.exit_code == 1
    assert printed_words(capsys.readouterr().out) == (
        "Planning rebase and migrations for 1 branch: branch-1 "
        "No branch was rebased, because this command did not write its heartbeat in the cache within 0.1 seconds. "
        "Run 'infrahub upgrade --rebase-branches' again once the cache answers. FAILED"
    )
    assert not heartbeat.running


async def test_rebase_of_an_upgrade_stops_its_heartbeat_after_the_last_branch(
    unconnected_db: InfrahubDatabase, capsys: pytest.CaptureFixture[str]
) -> None:
    """A branch at the current graph version is reported and not rebased, so the command sends no query."""
    cache = MemoryCache()
    branch = Branch(name=BRANCH_NAME, graph_version=GRAPH_VERSION)
    heartbeat = build_command_heartbeat(
        cache=cache, interval_seconds=HEARTBEAT_INTERVAL_SECONDS, first_beat_timeout_seconds=2
    )

    await trigger_rebase_branches(db=unconnected_db, branches=[branch], heartbeat=heartbeat)

    assert not heartbeat.running
    assert set(cache.storage) == {f"workers:command:active:{WORKER_IDENTITY}"}
    assert printed_words(capsys.readouterr().out) == (
        "Planning rebase and migrations for 1 branch: branch-1 "
        "Ignoring branch rebase and migrations for 'branch-1' (ID: None), it is already up-to-date"
    )


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in REBASES_THAT_LEAVE_THE_BRANCH_UNCHANGED])
async def test_upgrade_ends_without_an_error_after_a_rebase_that_left_its_branch_unchanged(
    case: FailedRebaseCase,
    unconnected_db: InfrahubDatabase,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(registry, "_schema", FailingSchemaManager(error=case.error))
    heartbeat = build_command_heartbeat(
        cache=MemoryCache(), interval_seconds=HEARTBEAT_INTERVAL_SECONDS, first_beat_timeout_seconds=2
    )

    await trigger_rebase_branches(db=unconnected_db, branches=build_branches_to_rebase(), heartbeat=heartbeat)

    assert printed_words(capsys.readouterr().out) == (
        "Planning rebase and migrations for 2 branches: branch-1, branch-2 Rebased branch 'branch-1' (ID: None) FAILED "
        f"{REPORT_OF_THE_NEXT_BRANCH}"
    )


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in REBASES_THAT_EXIT_WITH_AN_ERROR])
async def test_upgrade_prints_the_error_and_exits_with_an_error_after_a_rebase_that_was_not_undone(
    case: UnexpectedErrorCase,
    unconnected_db: InfrahubDatabase,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(registry, "_schema", FailingSchemaManager(error=case.error))
    heartbeat = build_command_heartbeat(
        cache=MemoryCache(), interval_seconds=HEARTBEAT_INTERVAL_SECONDS, first_beat_timeout_seconds=2
    )

    with pytest.raises(typer.Exit, match=r"^1$"):
        await trigger_rebase_branches(db=unconnected_db, branches=build_branches_to_rebase(), heartbeat=heartbeat)

    report = printed_words(capsys.readouterr().out)
    assert case.printed_error in report
    assert report.endswith(
        f"Rebased branch 'branch-1' (ID: None) FAILED {REPORT_OF_THE_NEXT_BRANCH} "
        "The rebase of 1 branch raised an unexpected error: branch-1. "
        "Read the errors above, then run 'infrahub upgrade --rebase-branches' again. FAILED"
    )
