from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.branch.enums import BranchStatus
from infrahub.core.schema_change.staging.apply_state import StagedApplyState
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import BranchNeedsRebaseError, MergeRefusedError, ValidationError

from .refusals import (
    describe_rebase_that_has_not_ended,
    describe_running_rebase,
    describe_stopped_rebase,
    describe_write_refused_until_rebase_ends,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from infrahub.core.branch import Branch
    from infrahub.core.schema_change.protocols import ApplyStateReader

STOPPED_REBASE_STATES = frozenset({StagedApplyState.STOPPED, StagedApplyState.STOPPED_WITHOUT_LOCK})
"""The states of a rebase that no worker runs, which the next rebase of the branch or the merge watcher ends."""


class RebaseGate:
    """Reads the state of the rebase of a branch, and refuses each request that is not allowed until the rebase has ended.

    A branch holds the start time of a rebase from the start of that rebase until its end. Each method reads the start
    time from the branch object that it receives, or receives the start time itself, so the caller chooses whether the
    start time comes from the database.
    The refusals of a merge, of a write and of a deletion under the rebase lock read the start time only, so a caller
    calls them on the class, with no cache.
    """

    def __init__(self, *, state_reader: ApplyStateReader, clock: Callable[[], Timestamp]) -> None:
        self.state_reader = state_reader
        self.clock = clock

    async def read_state(self, *, branch: Branch) -> StagedApplyState:
        """Return whether a rebase of the branch runs or stopped, from the start time that the branch object holds."""
        return await self.state_reader.read(
            branch=branch.name,
            operation_started_at=None if branch.rebase_started_at is None else Timestamp(branch.rebase_started_at),
            now=self.clock(),
        )

    async def read_state_of_started_rebase(self, *, branch_name: str, started_at: Timestamp) -> StagedApplyState:
        """Return whether the rebase of a branch runs or stopped, from the start time that the database holds for it."""
        return await self.state_reader.read(branch=branch_name, operation_started_at=started_at, now=self.clock())

    async def refuse_rebase(self, *, branch: Branch) -> None:
        """Refuse a rebase of a branch while another rebase of the branch runs.

        A rebase that stopped is not refused, because the next rebase of the branch ends it before it rebases.

        Raises:
            ValidationError: When a rebase of the branch runs.

        """
        if await self.read_state(branch=branch) is StagedApplyState.RUNNING:
            raise ValidationError(describe_running_rebase(branch_name=branch.name))

    async def refuse_deletion(self, *, branch: Branch) -> None:
        """Refuse the deletion of a branch that holds the start time of a rebase.

        A branch with the status `DELETING` whose rebase stopped is accepted, because nothing ends the stopped rebase
        of a branch that is being deleted.

        Raises:
            ValidationError: When a rebase of the branch runs, or stopped and was not ended yet. The text of a stopped
                rebase says what ends it.

        """
        if branch.rebase_started_at is None:
            return
        if await self.read_state(branch=branch) is StagedApplyState.RUNNING:
            raise ValidationError(describe_running_rebase(branch_name=branch.name))
        if branch.status is BranchStatus.DELETING:
            return
        raise ValidationError(describe_stopped_rebase(branch_name=branch.name))

    @staticmethod
    def refuse_deletion_under_rebase_lock(*, branch: Branch) -> None:
        """Refuse the deletion of a branch whose rebase stopped, for a caller that holds the rebase lock of the branch.

        No worker runs a rebase of the branch while the caller holds its rebase lock, so the state of the rebase is
        not read: a start time is that of a rebase that stopped. A branch with the status `DELETING` is accepted,
        because nothing ends the stopped rebase of a branch that is being deleted.

        Raises:
            ValidationError: When the branch holds the start time of a rebase and is not being deleted. The text says
                what ends the stopped rebase.

        """
        if branch.rebase_started_at is None or branch.status is BranchStatus.DELETING:
            return
        raise ValidationError(describe_stopped_rebase(branch_name=branch.name))

    @staticmethod
    def refuse_merge_request(*, branch: Branch) -> None:
        """Refuse a request to merge a branch, or a proposed change whose source branch it is.

        Raises:
            ValidationError: When the branch holds the start time of a rebase, whether that rebase runs or stopped.

        """
        if branch.rebase_started_at is not None:
            raise ValidationError(describe_rebase_that_has_not_ended(branch_name=branch.name))

    @staticmethod
    def refuse_merge(*, branch: Branch) -> None:
        """Refuse the merge of a branch by the task that merges it.

        Raises:
            MergeRefusedError: When the branch holds the start time of a rebase, whether that rebase runs or stopped.

        """
        if branch.rebase_started_at is not None:
            raise MergeRefusedError(describe_rebase_that_has_not_ended(branch_name=branch.name))

    @staticmethod
    def refuse_write(*, branch: Branch) -> None:
        """Refuse a write on a branch.

        Raises:
            BranchNeedsRebaseError: When the branch holds the start time of a rebase, whether that rebase runs or
                stopped.

        """
        if branch.rebase_started_at is not None:
            raise BranchNeedsRebaseError(
                identifier=branch.name, message=describe_write_refused_until_rebase_ends(branch_name=branch.name)
            )
