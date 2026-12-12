from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from infrahub.core.schema_change.enums import SchemaChangeApplicationStatus

if TYPE_CHECKING:
    from infrahub.core.schema_change.merge_application_repository import MergeApplicationRecord
    from infrahub.core.schema_change.protocols import MergeApplicationStore

OPEN_APPLICATION_STATUSES = frozenset({SchemaChangeApplicationStatus.RUNNING, SchemaChangeApplicationStatus.APPLIED})
"""The statuses of the application of a merge that has not ended."""

UNREVERTED_APPLICATION_STATUSES = OPEN_APPLICATION_STATUSES | {SchemaChangeApplicationStatus.FAILED}
"""The statuses of the application of a merge whose writes the graph can still hold."""

COPY_HOLDING_APPLICATION_STATUSES = frozenset(
    {SchemaChangeApplicationStatus.APPLIED, SchemaChangeApplicationStatus.FAILED}
)
"""The statuses of an application whose schema changes the default branch can hold, since the completion writes them with the applied status."""

REVERTED_STATUSES = frozenset({SchemaChangeApplicationStatus.ROLLED_BACK, SchemaChangeApplicationStatus.REFUSED})


@dataclass(frozen=True)
class FailedMergeApplication:
    """The application of a merge that failed, and how to close it once the rollback ends or fails."""

    record: MergeApplicationRecord
    reverted_status: SchemaChangeApplicationStatus
    """Rolled back or refused: the status of the application when the rollback ends."""

    reverted_error: str
    """The error of the application when the rollback ends."""

    failed_error: str
    """The error of the application when the rollback fails."""


class MergeApplicationCloser:
    """Close the application of a merge that did not end, as failed, or as rolled back or refused once it is reverted."""

    def __init__(self, merge_applications: MergeApplicationStore) -> None:
        self.merge_applications = merge_applications

    async def close(
        self, *, application: MergeApplicationRecord, status: SchemaChangeApplicationStatus, error: str, user_id: str
    ) -> None:
        """Set the application to `status` with `error`, unless an earlier close or the checks before the merge closed it.

        As failed, it closes a running or applied application and keeps the schema changes that the merge wrote on the
        default branch, because the graph still holds the merge. As rolled back or refused, it also closes a failed
        application, and deletes those schema changes first when the status of the application does not rule them out.

        Raises:
            ValueError: When `status` is not failed, rolled back or refused.

        """
        current = application.application.status
        if status is SchemaChangeApplicationStatus.FAILED:
            if current not in OPEN_APPLICATION_STATUSES:
                return
        elif status in REVERTED_STATUSES:
            if current not in UNREVERTED_APPLICATION_STATUSES:
                return
            if current in COPY_HOLDING_APPLICATION_STATUSES:
                await self.merge_applications.undo_merge_completion(application_id=application.application.uuid)
        else:
            raise ValueError(f"The application of a merge cannot be closed with the status {status.value}")
        await self.merge_applications.close_merge_application(
            application_id=application.application.uuid, status=status, error=error, user_id=user_id
        )
