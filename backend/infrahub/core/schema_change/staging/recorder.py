from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from infrahub.core.schema_change.protocols import StagedApplyRecorder
from infrahub.exceptions import SchemaChangeRecordNotFoundError

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema_change.repository import StartedApply
    from infrahub.core.schema_change.version_resolver import SchemaChangeVersion, SchemaChangeVersionResolver
    from infrahub.core.timestamp import Timestamp


class StagedApplyStore(Protocol):
    async def start_staged_apply(
        self,
        *,
        schema_change_id: str,
        branch: str,
        at: Timestamp,
        branch_schema_changed_at: Timestamp | None,
        user_id: str,
    ) -> StartedApply | None: ...

    async def set_staged_apply_update_at(self, *, application_id: str, at: Timestamp) -> bool: ...

    async def mark_staged_applied(
        self, *, application_id: str, version: int, parent_id: str | None, applied_at: Timestamp, user_id: str
    ) -> bool: ...

    async def mark_staged_refused(self, *, application_id: str, text: str, user_id: str) -> bool: ...

    async def mark_staged_failed(self, *, application_id: str, error: str, user_id: str) -> bool: ...


class StagedSchemaChangeRecorder(StagedApplyRecorder):
    """Record an apply of a staged schema change as an application with one step, and move its records through their statuses.

    The caller must hold the schema lock from the resolution of the version until the completion writes it.
    """

    def __init__(self, repository: StagedApplyStore, version_resolver: SchemaChangeVersionResolver) -> None:
        self.repository = repository
        self.version_resolver = version_resolver

    async def start(
        self,
        *,
        schema_change_id: str,
        branch: str,
        at: Timestamp,
        branch_schema_changed_at: Timestamp | None,
        user_id: str,
    ) -> StartedApply | None:
        """Create the running application of an apply at `at`, with its one running step; the schema change stays staged.

        Args:
            schema_change_id: The staged schema change to apply.
            branch: The branch that the schema change is staged on.
            at: The time the apply starts, which the step holds until the update of the apply starts.
            branch_schema_changed_at: The time the schema of the branch last changed before the apply.
            user_id: The user who applies the schema change.

        Returns:
            The IDs of the records; None, and nothing created, when the schema change is not staged on the branch or
            an application of an apply of it is running.

        """
        return await self.repository.start_staged_apply(
            schema_change_id=schema_change_id,
            branch=branch,
            at=at,
            branch_schema_changed_at=branch_schema_changed_at,
            user_id=user_id,
        )

    async def refuse(self, *, started: StartedApply, text: str, user_id: str) -> bool:
        """Set the application to refused with the text and its step to not reached; the schema change stays staged.

        Returns:
            Whether the application was set to refused; False when its records are no longer stored.

        """
        return await self.repository.mark_staged_refused(
            application_id=started.application_id, text=text, user_id=user_id
        )

    async def start_update(self, *, started: StartedApply, at: Timestamp) -> bool:
        """Set the timestamp of the step to `at`, the timestamp of the graph writes of the update, before the update starts.

        Returns false, and writes nothing, when the application is no longer the running application of the apply.
        """
        return await self.repository.set_staged_apply_update_at(application_id=started.application_id, at=at)

    async def resolve_version(self, *, branch: Branch) -> SchemaChangeVersion:
        """Return the next version of the branch and its parent, which the completion of the apply writes."""
        return await self.version_resolver.resolve_next(branch=branch)

    async def complete(
        self, *, started: StartedApply, version: SchemaChangeVersion, applied_at: Timestamp, user_id: str
    ) -> None:
        """Set the schema change, the step and the application to applied, with the version and its parent.

        The impact of the schema change is deleted.

        Raises:
            SchemaChangeRecordNotFoundError: When the schema change, its step, its application or the parent is no
                longer stored.

        """
        applied = await self.repository.mark_staged_applied(
            application_id=started.application_id,
            version=version.version,
            parent_id=version.parent_id,
            applied_at=applied_at,
            user_id=user_id,
        )
        if not applied:
            raise SchemaChangeRecordNotFoundError(schema_change_id=started.schema_change_id)

    async def fail(self, *, started: StartedApply, error: str, user_id: str) -> bool:
        """Set the application and its step to failed with the error; the schema change stays staged.

        An applied migration record of the step becomes rolled back, a waiting one cancelled, and a running one failed
        with the error added to its errors; a failed one stays failed.

        Returns:
            Whether the application was set to failed; False when its records are no longer stored.

        """
        return await self.repository.mark_staged_failed(
            application_id=started.application_id, error=error, user_id=user_id
        )
