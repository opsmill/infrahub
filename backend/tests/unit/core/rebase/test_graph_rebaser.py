from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub import config
from infrahub.core.branch import Branch
from infrahub.core.rebase.graph_rebaser import BranchGraphRebaser
from infrahub.core.timestamp import Timestamp
from tests.unit.core.schema_change.helpers import TransientFailingDatabase

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Generator

BRANCH = Branch(name="device-serials")
REBASE_AT = Timestamp("2026-03-02T09:00:00.000000Z")
BATCH_SIZE = 500
RETRY_LIMIT = 3
NBR_EDGES_OF_THE_RUN_THAT_ENDED = 7


@pytest.fixture
def database_retries_without_wait() -> Generator[None]:
    """Run a write that fails with a transient database error up to `RETRY_LIMIT` times, without waiting."""
    settings = config.SETTINGS.database
    original = (settings.retry_limit, settings.retry_base_delay, settings.retry_max_delay, settings.retry_jitter_max)
    settings.retry_limit = RETRY_LIMIT
    settings.retry_base_delay = 0.0
    settings.retry_max_delay = 0.0
    settings.retry_jitter_max = 0.0
    yield
    settings.retry_limit, settings.retry_base_delay, settings.retry_max_delay, settings.retry_jitter_max = original


@dataclass(frozen=True)
class PassCase:
    name: str
    query_name: str
    run: Callable[[BranchGraphRebaser], Awaitable[int]]
    """Runs the pass and returns its count of edges."""


PASS_CASES = [
    PassCase(
        name="move",
        query_name="rebase-move-edges",
        run=lambda graph_rebaser: graph_rebaser.move(branch=BRANCH, at=REBASE_AT),
    ),
    PassCase(
        name="restore",
        query_name="rebase-start-times-restore",
        run=lambda graph_rebaser: graph_rebaser.restore(branch=BRANCH),
    ),
    PassCase(
        name="delete_closed_edges",
        query_name="rebase-closed-edges-delete",
        run=lambda graph_rebaser: graph_rebaser.delete_closed_edges(branch=BRANCH, at=REBASE_AT),
    ),
    PassCase(
        name="remove_start_times",
        query_name="rebase-start-times-remove",
        run=lambda graph_rebaser: graph_rebaser.remove_start_times(branch=BRANCH),
    ),
]


@pytest.mark.usefixtures("database_retries_without_wait")
@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in PASS_CASES])
async def test_pass_runs_again_after_a_transient_error_and_returns_the_count_of_the_run_that_ended(
    case: PassCase,
) -> None:
    db = TransientFailingDatabase(
        failing_query_name=case.query_name, nbr_failures=1, row={"nbr_edges": NBR_EDGES_OF_THE_RUN_THAT_ENDED}
    )

    nbr_edges = await case.run(BranchGraphRebaser(db=db, batch_size=BATCH_SIZE))

    assert nbr_edges == NBR_EDGES_OF_THE_RUN_THAT_ENDED
    assert db.write_names == [case.query_name, case.query_name]
