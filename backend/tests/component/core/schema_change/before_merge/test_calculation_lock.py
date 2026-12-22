from __future__ import annotations

from uuid import uuid4

from infrahub.core.schema_change.before_merge.state_reader import (
    BeforeMergeCalculationState,
    BeforeMergeCalculationStateReader,
)
from infrahub.core.schema_change.constants import (
    SCHEMA_CHANGE_BEFORE_MERGE_RESULT_LOCK_NAMESPACE,
    SCHEMA_CHANGE_BEFORE_MERGE_RESULT_LOCK_TTL_SECONDS,
    SCHEMA_CHANGE_IMPACT_STAGE_VALIDATION,
)
from infrahub.core.schema_change.enums import SchemaChangeImpactStatus, SchemaChangeImpactType
from infrahub.core.schema_change.models import SchemaChangeImpact
from infrahub.core.timestamp import Timestamp
from infrahub.lock import InfrahubLockRegistry


async def test_another_worker_observes_the_calculation_lock(redis: dict[int, int] | None) -> None:
    worker = InfrahubLockRegistry(local_only=False)
    observer = InfrahubLockRegistry(local_only=False)
    assert worker.connection is not None
    assert observer.connection is not None
    async with worker.connection, observer.connection:
        record = SchemaChangeImpact(
            uuid="impact",
            impact_type=SchemaChangeImpactType.BEFORE_MERGE,
            branch=f"feature-{uuid4()}",
            status=SchemaChangeImpactStatus.RUNNING,
            calculated_at=Timestamp().to_string(),
            calculated_by="requester",
            resolutions_hash="",
            refusals=(),
            stage=SCHEMA_CHANGE_IMPACT_STAGE_VALIDATION,
        )
        reader = BeforeMergeCalculationStateReader(lock_registry=observer, grace_period_seconds=0, clock=Timestamp)
        async with worker.get(
            name=record.branch,
            namespace=SCHEMA_CHANGE_BEFORE_MERGE_RESULT_LOCK_NAMESPACE,
            ttl=SCHEMA_CHANGE_BEFORE_MERGE_RESULT_LOCK_TTL_SECONDS,
            renew=True,
        ):
            assert await reader.read(record=record) is BeforeMergeCalculationState.RUNNING
        assert await reader.read(record=record) is BeforeMergeCalculationState.STOPPED
