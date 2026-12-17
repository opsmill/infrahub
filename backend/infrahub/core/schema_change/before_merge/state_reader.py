from __future__ import annotations

from dataclasses import replace
from enum import Enum
from typing import TYPE_CHECKING

from infrahub.core.schema_change.constants import (
    SCHEMA_CHANGE_BEFORE_MERGE_RESULT_LOCK_NAMESPACE,
    SCHEMA_CHANGE_BEFORE_MERGE_RESULT_LOCK_TTL_SECONDS,
    SCHEMA_CHANGE_BEFORE_MERGE_RESULT_NOT_STARTED_ERROR,
    SCHEMA_CHANGE_BEFORE_MERGE_RESULT_STOPPED_ERROR,
    SCHEMA_CHANGE_IMPACT_STAGE_WAITING,
)
from infrahub.core.schema_change.enums import SchemaChangeImpactStatus
from infrahub.core.timestamp import Timestamp

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from infrahub.core.schema_change.models import SchemaChangeImpact
    from infrahub.lock import InfrahubLock, InfrahubLockRegistry


class BeforeMergeCalculationState(Enum):
    RUNNING = SchemaChangeImpactStatus.RUNNING.value
    DONE = SchemaChangeImpactStatus.DONE.value
    FAILED = SchemaChangeImpactStatus.FAILED.value
    STOPPED = "stopped"
    NOT_STARTED = "not_started"


def calculation_lock(*, lock_registry: InfrahubLockRegistry, branch_name: str, ttl_seconds: int) -> InfrahubLock:
    return lock_registry.get(
        name=branch_name, namespace=SCHEMA_CHANGE_BEFORE_MERGE_RESULT_LOCK_NAMESPACE, ttl=ttl_seconds, renew=True
    )


def worker_start_expired(*, record: SchemaChangeImpact, grace_period_seconds: int, now: Timestamp) -> bool:
    return Timestamp(record.calculated_at).add(seconds=grace_period_seconds) < now


class BeforeMergeCalculationStateReader:
    def __init__(
        self, *, lock_registry: InfrahubLockRegistry, grace_period_seconds: int, clock: Callable[[], Timestamp]
    ) -> None:
        self.lock_registry = lock_registry
        self.grace_period_seconds = grace_period_seconds
        self.clock = clock

    async def read_result(
        self, *, record: SchemaChangeImpact, reread: Callable[[], Awaitable[SchemaChangeImpact | None]]
    ) -> SchemaChangeImpact | None:
        """Confirm an apparent interruption on the writer before reporting a failure to a polling client."""
        state = await self.read(record=record)
        if state not in {BeforeMergeCalculationState.NOT_STARTED, BeforeMergeCalculationState.STOPPED}:
            return record

        # A worker can store its result and release its lock between the first read and the lock check.
        current = await reread()
        if (
            current is None
            or current.uuid != record.uuid
            or current.status is not SchemaChangeImpactStatus.RUNNING
            or current.stage != record.stage
        ):
            return current
        error = (
            SCHEMA_CHANGE_BEFORE_MERGE_RESULT_NOT_STARTED_ERROR
            if state is BeforeMergeCalculationState.NOT_STARTED
            else SCHEMA_CHANGE_BEFORE_MERGE_RESULT_STOPPED_ERROR
        )
        return replace(current, status=SchemaChangeImpactStatus.FAILED, error=error, stage=None)

    async def read(self, *, record: SchemaChangeImpact) -> BeforeMergeCalculationState:
        if record.status is not SchemaChangeImpactStatus.RUNNING:
            return BeforeMergeCalculationState(record.status.value)
        if record.stage == SCHEMA_CHANGE_IMPACT_STAGE_WAITING:
            if worker_start_expired(record=record, grace_period_seconds=self.grace_period_seconds, now=self.clock()):
                return BeforeMergeCalculationState.NOT_STARTED
            return BeforeMergeCalculationState.RUNNING
        lock = calculation_lock(
            lock_registry=self.lock_registry,
            branch_name=record.branch,
            ttl_seconds=SCHEMA_CHANGE_BEFORE_MERGE_RESULT_LOCK_TTL_SECONDS,
        )
        return BeforeMergeCalculationState.RUNNING if await lock.locked() else BeforeMergeCalculationState.STOPPED
