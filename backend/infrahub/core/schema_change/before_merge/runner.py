from __future__ import annotations

from typing import TYPE_CHECKING

from redis.exceptions import RedisError

from infrahub.core.schema_change.before_merge.models import BeforeMergeResult, BeforeMergeValidation
from infrahub.core.schema_change.before_merge.state_reader import calculation_lock
from infrahub.core.schema_change.constants import (
    SCHEMA_CHANGE_BEFORE_MERGE_RESULT_DIFF_UPDATE_ERROR,
    SCHEMA_CHANGE_BEFORE_MERGE_RESULT_LOCK_ERROR,
    SCHEMA_CHANGE_BEFORE_MERGE_RESULT_MIGRATION_COUNT_ERROR,
    SCHEMA_CHANGE_BEFORE_MERGE_RESULT_READ_ERROR,
    SCHEMA_CHANGE_BEFORE_MERGE_RESULT_STORE_ERROR,
    SCHEMA_CHANGE_BEFORE_MERGE_RESULT_VALIDATION_ERROR,
    SCHEMA_CHANGE_IMPACT_STAGE_DIFF_UPDATE,
    SCHEMA_CHANGE_IMPACT_STAGE_MIGRATION_COUNT,
    SCHEMA_CHANGE_IMPACT_STAGE_READ,
    SCHEMA_CHANGE_IMPACT_STAGE_STORE,
    SCHEMA_CHANGE_IMPACT_STAGE_VALIDATION,
)
from infrahub.core.schema_change.enums import SchemaChangeImpactStatus
from infrahub.core.schema_change.record_errors import MERGE_RECORD_ERRORS
from infrahub.exceptions import LockError
from infrahub.log import get_run_logger

if TYPE_CHECKING:
    from collections.abc import Callable

    from infrahub.core.branch import Branch
    from infrahub.core.schema_change.before_merge.protocols import (
        BeforeMergeCalculationStore,
        BeforeMergeCounter,
        BeforeMergeNodeIdSource,
        BeforeMergeReadingSource,
        BeforeMergeRecordSource,
        BeforeMergeValidator,
        BranchDiffLocker,
        BranchDiffUpdater,
        UpdatedBranchDiff,
    )
    from infrahub.core.schema_change.models import SchemaChangeImpact
    from infrahub.core.schema_change.protocols import BranchRegistrySchemaReader
    from infrahub.core.timestamp import Timestamp
    from infrahub.lock import InfrahubLockRegistry


_STAGE_ERRORS = {
    SCHEMA_CHANGE_IMPACT_STAGE_DIFF_UPDATE: SCHEMA_CHANGE_BEFORE_MERGE_RESULT_DIFF_UPDATE_ERROR,
    SCHEMA_CHANGE_IMPACT_STAGE_READ: SCHEMA_CHANGE_BEFORE_MERGE_RESULT_READ_ERROR,
    SCHEMA_CHANGE_IMPACT_STAGE_VALIDATION: SCHEMA_CHANGE_BEFORE_MERGE_RESULT_VALIDATION_ERROR,
    SCHEMA_CHANGE_IMPACT_STAGE_MIGRATION_COUNT: SCHEMA_CHANGE_BEFORE_MERGE_RESULT_MIGRATION_COUNT_ERROR,
    SCHEMA_CHANGE_IMPACT_STAGE_STORE: SCHEMA_CHANGE_BEFORE_MERGE_RESULT_STORE_ERROR,
}


class BeforeMergeCalculationRunner:
    """Calculate the requested result while it is still the branch's running calculation."""

    def __init__(
        self,
        *,
        repository: BeforeMergeCalculationStore,
        lock_registry: InfrahubLockRegistry,
        lock_ttl_seconds: int,
        current_schemas: BranchRegistrySchemaReader,
        diff_coordinator: BranchDiffUpdater,
        diff_locker: BranchDiffLocker,
        source_branch: Branch,
        destination_branch: Branch,
        reader: BeforeMergeReadingSource,
        node_id_reader: BeforeMergeNodeIdSource,
        step_validator: BeforeMergeValidator,
        migration_counter: BeforeMergeCounter,
        record_builder: BeforeMergeRecordSource,
        clock: Callable[[], Timestamp],
    ) -> None:
        self.repository = repository
        self.lock_registry = lock_registry
        self.lock_ttl_seconds = lock_ttl_seconds
        self.current_schemas = current_schemas
        self.diff_coordinator = diff_coordinator
        self.diff_locker = diff_locker
        self.source_branch = source_branch
        self.destination_branch = destination_branch
        self.reader = reader
        self.node_id_reader = node_id_reader
        self.step_validator = step_validator
        self.migration_counter = migration_counter
        self.record_builder = record_builder
        self.clock = clock

    async def run(self, *, branch_name: str, impact_id: str) -> None:
        if branch_name != self.source_branch.name:
            raise ValueError("The calculation must run on its source branch")
        try:
            lock = calculation_lock(
                lock_registry=self.lock_registry, branch_name=branch_name, ttl_seconds=self.lock_ttl_seconds
            )
            await lock.acquire()
        except (LockError, RedisError, ValueError):
            await self._fail(impact_id=impact_id, error=SCHEMA_CHANGE_BEFORE_MERGE_RESULT_LOCK_ERROR)
            return
        try:
            record = await self._running_request(impact_id=impact_id)
            if record is not None:
                await self._calculate(impact_id=record.uuid, user_id=record.calculated_by)
        finally:
            await lock.release()

    async def _running_request(self, *, impact_id: str) -> SchemaChangeImpact | None:
        try:
            record = await self.repository.get(branch=self.source_branch.name)
        except (*MERGE_RECORD_ERRORS, ValueError):
            await self._fail(impact_id=impact_id, error=SCHEMA_CHANGE_BEFORE_MERGE_RESULT_READ_ERROR)
            return None
        # A retry cannot resume a stopped calculation that readers have already seen as failed.
        if record is None or record.uuid != impact_id or record.status is not SchemaChangeImpactStatus.WAITING:
            return None
        return record

    async def _calculate(self, *, impact_id: str, user_id: str) -> None:
        stage = SCHEMA_CHANGE_IMPACT_STAGE_DIFF_UPDATE
        try:
            if not await self.repository.set_stage(impact_id=impact_id, stage=stage):
                return
            # The diff parser skips relationships the worker's registry does not recognize.
            await self.current_schemas.refresh_registry(branch_name=self.destination_branch.name)
            await self.current_schemas.refresh_registry(branch_name=self.source_branch.name)
            diff = await self._update_diff()

            stage = SCHEMA_CHANGE_IMPACT_STAGE_READ
            if not await self.repository.set_stage(impact_id=impact_id, stage=stage):
                return
            async with self.diff_locker.acquire_lock(
                target_branch_name=self.destination_branch.name,
                source_branch_name=self.source_branch.name,
                is_incremental=False,
            ):
                # A change written after the diff ends is not in the result, so the reading must not be later.
                reading = await self.reader.read(
                    branch=self.source_branch, default_branch=self.destination_branch, at=diff.to_time
                )
                node_ids = await self.node_id_reader.read(reading=reading)

            stage = SCHEMA_CHANGE_IMPACT_STAGE_VALIDATION
            if not await self.repository.set_stage(impact_id=impact_id, stage=stage):
                return
            steps = await self.step_validator.validate_steps(reading=reading, user_id=user_id)
            constraint_result = await self.step_validator.validate_data(reading=reading)
            validation = BeforeMergeValidation(steps=steps, constraint_result=constraint_result)

            stage = SCHEMA_CHANGE_IMPACT_STAGE_MIGRATION_COUNT
            if not await self.repository.set_stage(impact_id=impact_id, stage=stage):
                return
            counts = await self.migration_counter.count(reading=reading, validation=validation, node_ids=node_ids)

            stage = SCHEMA_CHANGE_IMPACT_STAGE_STORE
            if not await self.repository.set_stage(impact_id=impact_id, stage=stage):
                return
            result = BeforeMergeResult(reading=reading, validation=validation, counts=counts)
            records = self.record_builder.build(result=result, user_id=user_id)
            await self.repository.complete(impact_id=impact_id, records=records)
        # Diff, database and checker failures share no narrower type and may expose private data.
        except Exception:  # noqa: BLE001
            await self._fail(impact_id=impact_id, error=_STAGE_ERRORS[stage])

    async def _update_diff(self) -> UpdatedBranchDiff:
        """Update the diff of the branch, a second time when the first diff ends before this call."""
        started_at = self.clock()
        diff = await self.diff_coordinator.update_branch_diff(
            base_branch=self.destination_branch, diff_branch=self.source_branch
        )
        # A request that finds an update running gets the diff of that update, which can end before a change made since.
        if diff.to_time < started_at:
            diff = await self.diff_coordinator.update_branch_diff(
                base_branch=self.destination_branch, diff_branch=self.source_branch
            )
        return diff

    async def _fail(self, *, impact_id: str, error: str) -> None:
        get_run_logger().exception("Pre-merge calculation %s on branch %s failed", impact_id, self.source_branch.name)
        await self.repository.fail(impact_id=impact_id, error=error)
