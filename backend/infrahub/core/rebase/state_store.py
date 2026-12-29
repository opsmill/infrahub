from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.constants import SYSTEM_USER_ID
from infrahub.core.models import SchemaBranchHash
from infrahub.core.query.branch import (
    BranchGetRebaseStartedQuery,
    BranchStatusOutsideRebaseSetQuery,
    RebaseStateEndQuery,
    RebaseStateRestoreQuery,
    RebaseStateStartQuery,
)
from infrahub.core.timestamp import Timestamp
from infrahub.database import retry_db_transaction
from infrahub.exceptions import BranchNotFoundError, ValidationError

from .refusals import (
    describe_lost_start_time,
    describe_start_time_not_later_than_branched_from,
    describe_status_that_refuses_a_rebase,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.query.branch import (
        BranchGetRebaseStartedQueryResult,
        BranchRebaseStateQueryResult,
        BranchRebaseStateWriteQuery,
    )
    from infrahub.core.registry import Registry
    from infrahub.database import InfrahubDatabase


class RebaseBranchStateStore:
    """Writes the status of a branch with the two properties of its rebase, and reads the branches as the database holds them.

    The two properties are the start time of the rebase and the status of the branch from before the rebase. Each write
    is one statement on the `Branch` vertex, which decides on the values that the database holds, not on those of the
    branch object, and sets only the status, the two properties, the schema hash and the time of its change at the end
    of a rebase that moved the branch, the `branched_from` of a restore that is given one, and the time and the account
    of the write. A value that another writer saved for another property of the branch therefore stays. After the
    statement, the branch object holds the stored values of the properties that the statement sets.

    A write that ends a rebase changes the branch only while the database holds the start time that the branch object
    holds, so a worker whose rebase another worker ended changes neither the ended branch nor a later rebase of it.

    Each write of a rebase then replaces the cached copy of the branch with a copy of the branch object, unless the
    cached copy has another schema hash: this worker has then not loaded the stored schema of the branch, and the next
    refresh of the branches loads it. The write of a status outside a rebase leaves the cached copy to its writer. The
    store is the only writer of the cached copy of a branch during the rebase of that branch.
    """

    def __init__(self, *, db: InfrahubDatabase, branch_registry: Registry) -> None:
        self.db = db
        self.branch_registry = branch_registry

    async def refresh(self, *, branch: Branch) -> None:
        """Give the branch object each value that the database holds for the branch.

        Raises:
            BranchNotFoundError: When the database holds no branch of that name, or the branch is being deleted.

        """
        stored_branch = await Branch.get_by_name(db=self.db, name=branch.name)
        for field_name, value in stored_branch:
            setattr(branch, field_name, value)

    async def start(self, *, branch: Branch, at: Timestamp) -> None:
        """Store the status of the branch as its status from before, then set `NEED_REBASE` and the start time.

        Raises:
            ValueError: When the database holds the start time of a rebase for the branch. Nothing is written.
            ValidationError: When the status that the database holds for the branch accepts no rebase, such as
                `MERGING`, or when the start time is not later than the stored `branched_from`. Nothing is written.
            BranchNotFoundError: When the database no longer holds the branch.

        """
        query = RebaseStateStartQuery(
            branch_uuid=str(branch.get_uuid()), started_at=at, updated_at=Timestamp(), updated_by=SYSTEM_USER_ID
        )
        await self._write(query=query)
        started = query.get_data()
        if started is None:
            raise BranchNotFoundError(identifier=branch.name)
        if started.has_earlier_start_time:
            raise ValueError(
                f"Branch '{branch.name}' already holds the start time of a rebase: {started.state.rebase_started_at}"
            )
        if not started.is_status_accepted:
            raise ValidationError(
                describe_status_that_refuses_a_rebase(branch_name=branch.name, status=started.state.status.value)
            )
        # The end of a stopped rebase reads a `branched_from` at or after the start time as a branch that moved.
        if not started.is_at_later_than_branched_from:
            raise ValidationError(describe_start_time_not_later_than_branched_from(branch_name=branch.name))
        self._set_stored_state(branch=branch, state=started.state)
        self._cache(branch=branch)

    async def restore(self, *, branch: Branch, user_id: str) -> None:
        """Set the status that the branch had before the rebase, and clear the start time and the status from before.

        Raises:
            ValueError: When the database holds no status from before a rebase for the branch, or another start time
                than the branch object. Nothing is written.
            BranchNotFoundError: When the database no longer holds the branch.

        """
        await self._restore(branch=branch, branched_from=None, user_id=user_id)

    async def restore_with_branched_from(self, *, branch: Branch, branched_from: Timestamp, user_id: str) -> None:
        """Set the `branched_from` given and the status that the branch had before the rebase, and clear the start time and the status from before.

        Raises:
            ValueError: When the database holds no status from before a rebase for the branch, or another start time
                than the branch object. Nothing is written.
            BranchNotFoundError: When the database no longer holds the branch.

        """
        await self._restore(branch=branch, branched_from=branched_from, user_id=user_id)

    async def open(self, *, branch: Branch, schema_hash: SchemaBranchHash, user_id: str) -> None:
        """Set `OPEN` and the schema hash on the branch, and clear the start time and the status from before.

        A schema hash other than the one of the branch object also sets the time of the last change of the schema.
        This is the end of a rebase that succeeded, which the graph migrations of the branch follow.

        Raises:
            ValueError: When the database holds another start time than the branch object, or none. Nothing is written.
            BranchNotFoundError: When the database no longer holds the branch.

        """
        await self._end_moved(branch=branch, kept_statuses_before_rebase=[], schema_hash=schema_hash, user_id=user_id)

    async def open_unless_upgrade_needed(self, *, branch: Branch, schema_hash: SchemaBranchHash, user_id: str) -> None:
        """Set the schema hash on a branch that moved to the rebase time, and clear the start time and the status from before.

        A schema hash other than the one of the branch object also sets the time of the last change of the schema.
        This is the end of a rebase that no graph migration of the branch follows. The branch becomes `OPEN`, unless
        the status that the database holds from before the rebase is `NEED_UPGRADE_REBASE`, which the branch then
        keeps until a rebase that succeeds.

        Raises:
            ValueError: When the database holds another start time than the branch object, or none. Nothing is written.
            BranchNotFoundError: When the database no longer holds the branch.

        """
        await self._end_moved(
            branch=branch,
            kept_statuses_before_rebase=[BranchStatus.NEED_UPGRADE_REBASE],
            schema_hash=schema_hash,
            user_id=user_id,
        )

    async def set_status_outside_rebase(self, *, branch: Branch, status: BranchStatus) -> None:
        """Save a status that a writer other than a rebase of the branch gives the branch.

        While the database holds the start time of a rebase for the branch, the status is saved as the status from
        before the rebase, and the branch keeps `NEED_REBASE`. A restore of the branch then gives it the status given
        here. A rebase that succeeds opens the branch whatever the status given here, and a rebase that stopped or
        failed after the branch moved keeps only `NEED_UPGRADE_REBASE`.

        The write is not run again after a transient error of the database, because a caller can hold a transaction.

        Raises:
            BranchNotFoundError: When the database no longer holds the branch.

        """
        query = BranchStatusOutsideRebaseSetQuery(
            branch_uuid=str(branch.get_uuid()), status=status, updated_at=Timestamp(), updated_by=SYSTEM_USER_ID
        )
        await query.execute(db=self.db)
        state = query.get_stored_state()
        if state is None:
            raise BranchNotFoundError(identifier=branch.name)
        self._set_stored_state(branch=branch, state=state)

    def cache_branch_object(self, *, branch: Branch) -> None:
        """Replace the cached copy of the branch with the branch object itself.

        Each later change of the object is then a change of the cached branch, without another write of the cache.
        """
        self.branch_registry.refresh_cached_branch(branch)

    async def list_started(self) -> list[BranchGetRebaseStartedQueryResult]:
        """Return the name and the start time of the rebase of each branch that holds one, in the order of the names.

        A branch that is being deleted is left out.
        """
        query = BranchGetRebaseStartedQuery()
        await query.execute(db=self.db)
        return list(query.get_data())

    async def _restore(self, *, branch: Branch, branched_from: Timestamp | None, user_id: str) -> None:
        query = RebaseStateRestoreQuery(
            branch_uuid=str(branch.get_uuid()),
            started_at=branch.rebase_started_at,
            branched_from=branched_from,
            updated_at=Timestamp(),
            updated_by=user_id,
        )
        await self._write(query=query)
        restored = query.get_data()
        if restored is None:
            raise BranchNotFoundError(identifier=branch.name)
        if not restored.has_status_before_rebase:
            raise ValueError(f"Branch '{branch.name}' holds no status from before a rebase")
        if not restored.holds_start_time:
            raise ValueError(describe_lost_start_time(branch_name=branch.name, started_at=branch.rebase_started_at))
        self._set_stored_state(branch=branch, state=restored.state)
        if branched_from is not None:
            branch.branched_from = restored.state.branched_from
        self._cache(branch=branch)

    async def _end_moved(
        self,
        *,
        branch: Branch,
        kept_statuses_before_rebase: Sequence[BranchStatus],
        schema_hash: SchemaBranchHash,
        user_id: str,
    ) -> None:
        ended_at = Timestamp()
        is_schema_changed = branch.schema_hash is None or branch.schema_hash.main != schema_hash.main
        query = RebaseStateEndQuery(
            branch_uuid=str(branch.get_uuid()),
            started_at=branch.rebase_started_at,
            schema_hash=schema_hash.model_dump_json(),
            schema_changed_at=ended_at if is_schema_changed else None,
            kept_statuses_before_rebase=kept_statuses_before_rebase,
            updated_at=ended_at,
            updated_by=user_id,
        )
        await self._write(query=query)
        ended = query.get_data()
        if ended is None:
            raise BranchNotFoundError(identifier=branch.name)
        if not ended.holds_start_time:
            raise ValueError(describe_lost_start_time(branch_name=branch.name, started_at=branch.rebase_started_at))
        state = ended.state
        self._set_stored_state(branch=branch, state=state)
        branch.schema_hash = (
            None if state.schema_hash is None else SchemaBranchHash.model_validate_json(state.schema_hash)
        )
        branch.schema_changed_at = state.schema_changed_at
        self._cache(branch=branch)

    @retry_db_transaction(name="rebase_state_write")
    async def _write(self, *, query: BranchRebaseStateWriteQuery) -> None:
        """Run the statement, again after a transient error of the database."""
        await query.execute(db=self.db)

    @staticmethod
    def _set_stored_state(*, branch: Branch, state: BranchRebaseStateQueryResult) -> None:
        """Give the branch object the stored status, the two stored properties of the rebase, and the time and the account of the write."""
        branch.status = state.status
        branch.status_before_rebase = state.status_before_rebase
        branch.rebase_started_at = state.rebase_started_at
        branch.updated_at = state.updated_at
        branch.updated_by = state.updated_by

    def _cache(self, *, branch: Branch) -> None:
        """Replace the cached copy of the branch, unless that copy has another schema hash than the branch."""
        cached_branch = self.branch_registry.branch.get(branch.name)
        # A refresh of the branches loads a schema only when the cached hash differs from the stored hash.
        if cached_branch is not None and cached_branch.schema_hash != branch.schema_hash:
            return
        # The caller goes on changing its branch object, so the cache gets a copy.
        self.branch_registry.refresh_cached_branch(branch.model_copy(deep=True))
