from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

import pytest

from infrahub.core.schema_change.before_merge.result_reader import BeforeMergeResultReader
from infrahub.core.schema_change.before_merge.state_reader import BeforeMergeCalculationStateReader
from infrahub.core.schema_change.constants import SCHEMA_CHANGE_IMPACT_STAGE_READ
from infrahub.core.schema_change.enums import SchemaChangeImpactStatus
from infrahub.core.timestamp import Timestamp
from infrahub.lock import InfrahubLockRegistry

from .helpers import RecordingResultRepository, running_calculation, waiting_calculation

if TYPE_CHECKING:
    from infrahub.core.schema_change.models import SchemaChangeImpact

REQUEST_TIME = Timestamp("2026-03-02T09:10:00Z")
GRACE_PERIOD_SECONDS = 12
AFTER_GRACE_PERIOD = REQUEST_TIME.add(seconds=GRACE_PERIOD_SECONDS + 1)
WAITING = waiting_calculation(at=REQUEST_TIME)
STARTED = running_calculation(at=REQUEST_TIME, stage=SCHEMA_CHANGE_IMPACT_STAGE_READ)
COMPLETED = replace(
    STARTED,
    status=SchemaChangeImpactStatus.DONE,
    stage=None,
    branched_from=REQUEST_TIME.to_string(),
    schema_hash="branch",
    default_branch_schema_hash="main",
)


def _reader(*, repository: RecordingResultRepository, now: Timestamp) -> BeforeMergeResultReader:
    return BeforeMergeResultReader(
        repository=repository,
        state_reader=BeforeMergeCalculationStateReader(
            lock_registry=InfrahubLockRegistry(local_only=True),
            grace_period_seconds=GRACE_PERIOD_SECONDS,
            clock=lambda: now,
        ),
    )


@pytest.mark.parametrize("record", [None, WAITING, COMPLETED], ids=["missing", "waiting", "done"])
async def test_poll_reads_once_without_an_interruption(record: SchemaChangeImpact | None) -> None:
    repository = RecordingResultRepository(records=[record])
    reader = _reader(repository=repository, now=REQUEST_TIME)

    assert await reader.read(branch=WAITING.branch) == record
    assert repository.branches == [WAITING.branch]


async def test_poll_returns_a_calculation_that_still_waits_after_the_grace_period() -> None:
    repository = RecordingResultRepository(records=[WAITING])
    reader = _reader(repository=repository, now=AFTER_GRACE_PERIOD)

    assert await reader.read(branch=WAITING.branch) == WAITING
    assert repository.branches == [WAITING.branch]


@pytest.mark.parametrize(
    ("record", "current"),
    [
        pytest.param(STARTED, COMPLETED, id="completed-before-lock-check"),
        pytest.param(STARTED, replace(WAITING, uuid="replacement"), id="replaced"),
        pytest.param(STARTED, None, id="deleted"),
    ],
)
async def test_poll_returns_the_changed_result_after_an_apparent_interruption(
    record: SchemaChangeImpact, current: SchemaChangeImpact | None
) -> None:
    repository = RecordingResultRepository(records=[record, current])
    reader = _reader(repository=repository, now=AFTER_GRACE_PERIOD)

    assert await reader.read(branch=record.branch) == current
    assert repository.branches == [record.branch, record.branch]


async def test_poll_reports_an_interruption_only_when_the_running_record_is_unchanged() -> None:
    repository = RecordingResultRepository(records=[STARTED, replace(STARTED)])
    reader = _reader(repository=repository, now=AFTER_GRACE_PERIOD)

    assert await reader.read(branch=STARTED.branch) == replace(
        STARTED, status=SchemaChangeImpactStatus.FAILED, error="The calculation stopped before it finished.", stage=None
    )
    assert repository.branches == [STARTED.branch, STARTED.branch]
