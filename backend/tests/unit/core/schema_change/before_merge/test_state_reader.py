from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

import pytest

from infrahub.core.schema_change.before_merge.state_reader import (
    BeforeMergeCalculationState,
    BeforeMergeCalculationStateReader,
)
from infrahub.core.schema_change.constants import SCHEMA_CHANGE_IMPACT_STAGE_READ, SCHEMA_CHANGE_IMPACT_STAGE_WAITING
from infrahub.core.schema_change.enums import SchemaChangeImpactStatus
from infrahub.core.timestamp import Timestamp
from infrahub.lock import InfrahubLockRegistry
from tests.unit.core.schema_change.staging.helpers import SteppingClock

from .helpers import UnexpectedLockRegistry, running_calculation

if TYPE_CHECKING:
    from infrahub.core.schema_change.models import SchemaChangeImpact

REQUEST_TIME = Timestamp("2026-03-02T09:10:00Z")
GRACE_PERIOD_SECONDS = 12


async def test_waiting_calculation_runs_only_through_the_grace_period() -> None:
    record = running_calculation(at=REQUEST_TIME, stage=SCHEMA_CHANGE_IMPACT_STAGE_WAITING)
    reader = BeforeMergeCalculationStateReader(
        lock_registry=UnexpectedLockRegistry(local_only=True),
        grace_period_seconds=GRACE_PERIOD_SECONDS,
        clock=SteppingClock(start=REQUEST_TIME, step_seconds=GRACE_PERIOD_SECONDS),
    )
    assert await reader.read(record=record) is BeforeMergeCalculationState.RUNNING
    assert await reader.read(record=record) is BeforeMergeCalculationState.RUNNING
    assert await reader.read(record=record) is BeforeMergeCalculationState.NOT_STARTED


async def test_started_calculation_runs_only_while_its_branch_lock_is_held() -> None:
    record = running_calculation(at=REQUEST_TIME, stage=SCHEMA_CHANGE_IMPACT_STAGE_READ)
    registry = InfrahubLockRegistry(local_only=True)
    reader = BeforeMergeCalculationStateReader(
        lock_registry=registry, grace_period_seconds=GRACE_PERIOD_SECONDS, clock=lambda: REQUEST_TIME.add(seconds=100)
    )
    async with registry.get(name="other", namespace="schema-change-before-merge-result", ttl=60, renew=True):
        async with registry.get(name=record.branch, namespace="schema-change-before-merge-result", ttl=60, renew=True):
            assert await reader.read(record=record) is BeforeMergeCalculationState.RUNNING
        assert await reader.read(record=record) is BeforeMergeCalculationState.STOPPED


async def test_poll_returns_the_result_stored_before_the_worker_released_its_lock() -> None:
    record = running_calculation(at=REQUEST_TIME, stage=SCHEMA_CHANGE_IMPACT_STAGE_READ)
    completed = replace(
        record,
        status=SchemaChangeImpactStatus.DONE,
        stage=None,
        branched_from=REQUEST_TIME.to_string(),
        schema_hash="branch",
        default_branch_schema_hash="main",
    )
    reader = BeforeMergeCalculationStateReader(
        lock_registry=InfrahubLockRegistry(local_only=True), grace_period_seconds=GRACE_PERIOD_SECONDS, clock=Timestamp
    )

    async def reread() -> SchemaChangeImpact:
        return completed

    assert await reader.read_result(record=record, reread=reread) == completed


@pytest.mark.parametrize("replacement", [False, True], ids=["worker-started", "replaced"])
async def test_expired_wait_does_not_override_a_new_stage_or_calculation(replacement: bool) -> None:
    record = running_calculation(at=REQUEST_TIME, stage=SCHEMA_CHANGE_IMPACT_STAGE_WAITING)
    now = REQUEST_TIME.add(seconds=GRACE_PERIOD_SECONDS + 1)
    current = (
        replace(record, uuid="replacement", calculated_at=now.to_string())
        if replacement
        else replace(record, stage=SCHEMA_CHANGE_IMPACT_STAGE_READ)
    )
    reader = BeforeMergeCalculationStateReader(
        lock_registry=UnexpectedLockRegistry(local_only=True),
        grace_period_seconds=GRACE_PERIOD_SECONDS,
        clock=lambda: now,
    )

    async def reread() -> SchemaChangeImpact:
        return current

    assert await reader.read_result(record=record, reread=reread) == current


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (SchemaChangeImpactStatus.DONE, BeforeMergeCalculationState.DONE),
        (SchemaChangeImpactStatus.FAILED, BeforeMergeCalculationState.FAILED),
    ],
)
async def test_finished_calculation_keeps_its_status(
    status: SchemaChangeImpactStatus, expected: BeforeMergeCalculationState
) -> None:
    record = running_calculation(at=REQUEST_TIME, stage=SCHEMA_CHANGE_IMPACT_STAGE_READ)
    if status is SchemaChangeImpactStatus.DONE:
        record = replace(
            record,
            status=status,
            stage=None,
            branched_from=REQUEST_TIME.to_string(),
            schema_hash="branch",
            default_branch_schema_hash="main",
        )
    else:
        record = replace(record, status=status, stage=None, error="Failed")
    reader = BeforeMergeCalculationStateReader(
        lock_registry=UnexpectedLockRegistry(local_only=True),
        grace_period_seconds=GRACE_PERIOD_SECONDS,
        clock=Timestamp,
    )
    assert await reader.read(record=record) is expected
