from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, override

from infrahub.core.schema_change.merge_application_repository import CreatedMergeApplication
from infrahub.core.schema_change.protocols import MergeApplicationStore

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from infrahub.core.schema_change.enums import SchemaChangeApplicationStatus
    from infrahub.core.schema_change.merge_application_repository import MergeApplicationRecord, SchemaChangeCopy
    from infrahub.core.schema_change.models import SchemaChangeMigration
    from infrahub.core.schema_change.replay.planner import PlannedStep
    from infrahub.core.schema_change.replay.validation_runner import ValidationOutcome
    from infrahub.core.timestamp import Timestamp
    from tests.adapters.lock import LockTimeline

APPLICATION_ID = "0a6f2c1e-93d7-4b58-a1c4-7e2d9f5b3a60"
DELETE_UNAPPLIED_MERGE_APPLICATIONS = "delete_unapplied_merge_applications"
DELETE_MERGE_APPLICATIONS = "delete_merge_applications"
CREATE_MERGE_APPLICATION = "create_merge_application"
CLOSE_MERGE_APPLICATION = "close_merge_application"
CREATE_STEP_VALIDATION_RECORDS = "create_step_validation_records"
CREATE_FINAL_VALIDATION_RECORDS = "create_final_validation_records"
COMPLETE_MERGE_APPLICATION = "complete_merge_application"
GET_FAILED_MIGRATION = "get_failed_migration"
GET_MERGE_APPLICATION = "get_merge_application"
GET_LATEST_MERGE_APPLICATION = "get_latest_merge_application"
UNDO_MERGE_COMPLETION = "undo_merge_completion"
CHECKPOINTED_METHODS = frozenset(
    {DELETE_MERGE_APPLICATIONS, COMPLETE_MERGE_APPLICATION, CLOSE_MERGE_APPLICATION, UNDO_MERGE_COMPLETION}
)


@dataclass(frozen=True)
class MergeStoreCall:
    method: str
    arguments: dict[str, object]


class RecordingMergeApplicationStore(MergeApplicationStore):
    """A store of merge applications that keeps each call and appends its name to `order`, which it can share; it stores nothing.

    `create_merge_application` returns `APPLICATION_ID` and one step ID for each step, made from its position.
    """

    def __init__(self, order: list[str], timeline: LockTimeline | None = None) -> None:
        self.order = order
        self.timeline = timeline
        """Gets a checkpoint named after the method at each call of one of `CHECKPOINTED_METHODS`."""

        self.failed_migration: SchemaChangeMigration | None = None
        """What `get_failed_migration` returns."""

        self.failed_migration_error: Exception | None = None
        """What `get_failed_migration` raises, after it kept the call."""

        self.step_validation_error: Exception | None = None
        """What `create_step_validation_records` raises, after it kept the call."""

        self.final_validation_error: Exception | None = None
        """What `create_final_validation_records` raises, after it kept the call."""

        self.completion_stored = True
        """What `complete_merge_application` returns."""

        self.completion_error: Exception | None = None
        """What `complete_merge_application` raises, after it kept the call."""

        self.stored_application: MergeApplicationRecord | None = None
        """What `get_merge_application` and `get_latest_merge_application` return."""

        self.read_error: Exception | None = None
        """What `get_merge_application` and `get_latest_merge_application` raise, after they kept the call."""

        self.create_error: Exception | None = None
        """What `create_merge_application` raises, after it kept the call."""

        self.close_error: Exception | None = None
        """What `close_merge_application` raises, after it kept the call."""

        self.undo_error: Exception | None = None
        """What `undo_merge_completion` raises, after it kept the call."""

        self.calls: list[MergeStoreCall] = []

    def _record(self, method: str, **arguments: object) -> None:
        if self.timeline is not None and method in CHECKPOINTED_METHODS:
            self.timeline.checkpoint(method)
        self.order.append(method)
        self.calls.append(MergeStoreCall(method=method, arguments=arguments))

    def calls_of(self, method: str) -> list[dict[str, object]]:
        return [call.arguments for call in self.calls if call.method == method]

    @override
    async def delete_unapplied_merge_applications(self, *, branch: str, batch_size: int) -> int:
        self._record(DELETE_UNAPPLIED_MERGE_APPLICATIONS, branch=branch, batch_size=batch_size)
        return 1

    @override
    async def delete_merge_applications(self, *, branch: str, batch_size: int) -> int:
        self._record(DELETE_MERGE_APPLICATIONS, branch=branch, batch_size=batch_size)
        return 1

    @override
    async def create_merge_application(
        self,
        *,
        target_branch: str,
        source_branch: str,
        branched_from: Timestamp,
        at: Timestamp,
        steps: Sequence[PlannedStep],
        user_id: str,
    ) -> CreatedMergeApplication:
        self._record(
            CREATE_MERGE_APPLICATION,
            target_branch=target_branch,
            source_branch=source_branch,
            branched_from=branched_from,
            at=at,
            steps=tuple(steps),
            user_id=user_id,
        )
        if self.create_error is not None:
            raise self.create_error
        return CreatedMergeApplication(
            application_id=APPLICATION_ID, step_ids=tuple(f"step-{position}" for position in range(len(steps)))
        )

    @override
    async def close_merge_application(
        self, *, application_id: str, status: SchemaChangeApplicationStatus, error: str, user_id: str
    ) -> bool:
        self._record(
            CLOSE_MERGE_APPLICATION, application_id=application_id, status=status, error=error, user_id=user_id
        )
        if self.close_error is not None:
            raise self.close_error
        return True

    @override
    async def create_step_validation_records(self, *, validations: Mapping[str, Sequence[ValidationOutcome]]) -> None:
        self._record(
            CREATE_STEP_VALIDATION_RECORDS,
            validations={step_id: list(outcomes) for step_id, outcomes in validations.items()},
        )
        if self.step_validation_error is not None:
            raise self.step_validation_error

    @override
    async def create_final_validation_records(
        self, *, application_id: str, validations: Sequence[ValidationOutcome]
    ) -> None:
        self._record(CREATE_FINAL_VALIDATION_RECORDS, application_id=application_id, validations=list(validations))
        if self.final_validation_error is not None:
            raise self.final_validation_error

    @override
    async def complete_merge_application(
        self,
        *,
        application_id: str,
        default_branch: str,
        copies: Sequence[SchemaChangeCopy],
        parent_id: str | None,
        user_id: str,
    ) -> bool:
        self._record(
            COMPLETE_MERGE_APPLICATION,
            application_id=application_id,
            default_branch=default_branch,
            copies=list(copies),
            parent_id=parent_id,
            user_id=user_id,
        )
        if self.completion_error is not None:
            raise self.completion_error
        return self.completion_stored

    @override
    async def get_failed_migration(self, *, step_id: str) -> SchemaChangeMigration | None:
        self._record(GET_FAILED_MIGRATION, step_id=step_id)
        if self.failed_migration_error is not None:
            raise self.failed_migration_error
        return self.failed_migration

    @override
    async def get_merge_application(self, *, branch: str, merge_at: Timestamp) -> MergeApplicationRecord | None:
        self._record(GET_MERGE_APPLICATION, branch=branch, merge_at=merge_at)
        if self.read_error is not None:
            raise self.read_error
        return self.stored_application

    @override
    async def get_latest_merge_application(self, *, branch: str) -> MergeApplicationRecord | None:
        self._record(GET_LATEST_MERGE_APPLICATION, branch=branch)
        if self.read_error is not None:
            raise self.read_error
        return self.stored_application

    @override
    async def undo_merge_completion(self, *, application_id: str) -> bool:
        self._record(UNDO_MERGE_COMPLETION, application_id=application_id)
        if self.undo_error is not None:
            raise self.undo_error
        return True
