from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
import typer

from infrahub.cli.db import trigger_rebase_branches
from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.graph import GRAPH_VERSION
from infrahub.services.component import CommandHeartbeatWriter
from infrahub.services.heartbeat import WorkerHeartbeat
from infrahub.worker import WORKER_IDENTITY
from tests.adapters.cache import MemoryCache, UnreachableCache
from tests.adapters.log import FakeLogger
from tests.unit.cli.helpers import printed_words

if TYPE_CHECKING:
    from infrahub.database import InfrahubDatabase
    from infrahub.services.adapters.cache import InfrahubCache

BRANCH_NAME = "branch-1"
HEARTBEAT_INTERVAL_SECONDS = 0.05


def build_command_heartbeat(cache: InfrahubCache, first_beat_timeout_seconds: float) -> WorkerHeartbeat:
    async def cache_factory() -> InfrahubCache:
        return cache

    return WorkerHeartbeat(
        writer=CommandHeartbeatWriter(),
        cache_factory=cache_factory,
        log=FakeLogger(),
        interval_seconds=HEARTBEAT_INTERVAL_SECONDS,
        first_beat_timeout_seconds=first_beat_timeout_seconds,
    )


async def test_rebase_of_an_upgrade_rebases_no_branch_and_exits_with_an_error_when_no_heartbeat_is_written(
    unconnected_db: InfrahubDatabase, capsys: pytest.CaptureFixture[str]
) -> None:
    branch = Branch(name=BRANCH_NAME, status=BranchStatus.NEED_UPGRADE_REBASE, graph_version=GRAPH_VERSION - 1)
    heartbeat = build_command_heartbeat(cache=UnreachableCache(), first_beat_timeout_seconds=0.1)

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
    heartbeat = build_command_heartbeat(cache=cache, first_beat_timeout_seconds=2)

    await trigger_rebase_branches(db=unconnected_db, branches=[branch], heartbeat=heartbeat)

    assert not heartbeat.running
    assert set(cache.storage) == {f"workers:command:active:{WORKER_IDENTITY}"}
    assert printed_words(capsys.readouterr().out) == (
        "Planning rebase and migrations for 1 branch: branch-1 "
        "Ignoring branch rebase and migrations for 'branch-1' (ID: None), it is already up-to-date"
    )
