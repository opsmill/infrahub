"""Persist recomputed derived values and chain the next coalesced level."""

from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.merge.builder import build_default_branch_barrier
from infrahub.core.merge.merge_locker import MergeLocker
from infrahub.core.merge.python_target_sources import build_python_target_resolver
from infrahub.core.merge.recompute_coalescing import (
    CoalescedRecomputeBuilder,
    CoalescedRecomputeSubmitter,
    RecomputeChainSubmitter,
)
from infrahub.core.merge.write_blocker import MergeProtectionState, MergeWriteBlocker
from infrahub.core.recompute.bulk_write import BulkRecomputeWriter
from infrahub.core.registry import registry
from infrahub.events.constants import NodeMutationOrigin
from infrahub.exceptions import BranchNotFoundError
from infrahub.log import get_logger
from infrahub.workers.dependencies import get_cache, get_database, get_event_service, get_workflow

if TYPE_CHECKING:
    from infrahub.core.recompute.bulk_write import AttributeValueWrite, WrittenNode
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase
    from infrahub.events.models import EventContext

log = get_logger()


class MergeSourceWriteGuard:
    """Keep a recompute from writing on a branch while a merge reads that branch.

    A merge calculates the diff of its source branch, then copies the changes of the branch to the default branch.
    A value written on the branch between the two reaches the default branch without being in the diff, so the
    recompute after the merge finds that value up to date and does not recompute the values that read it.
    """

    def __init__(
        self, *, db: InfrahubDatabase, merge_write_blocker: MergeWriteBlocker, merge_locker: MergeLocker
    ) -> None:
        self._db = db
        self._merge_write_blocker = merge_write_blocker
        self._merge_locker = merge_locker

    async def allows_write(self, *, branch_name: str) -> bool:
        """Wait for the end of a merge of the branch, then tell if the branch still takes the write.

        After a merge that succeeded, the recompute on the default branch covers the value. After a merge that was
        rolled back, the branch is open again and takes the write. A merge that failed keeps the branch read-only.
        A failure to read the merge protection allows the write, as before this guard.
        """
        try:
            protection = await self._merge_write_blocker.get()
        except Exception:
            log.exception("Unable to read the merge protection, the recompute writes its values")
            return True
        if protection is None or protection.branch != branch_name:
            return True
        if protection.state == MergeProtectionState.MERGE_FAILED:
            return False

        # The merge holds this lock from its start to the end of its last step, so taking it waits for that end.
        async with self._merge_locker.acquire_global_lock():
            pass

        try:
            branch = await Branch.get_by_name(db=self._db, name=branch_name)
        except BranchNotFoundError:
            return False
        return branch.status in {BranchStatus.OPEN, BranchStatus.NEED_REBASE}


class BulkRecomputeDispatcher:
    """Persist recomputed values in one bulk write; on a coalesced pass, dispatch the next level.

    A coalesced pass stamps the write with the recompute origin and drives the next level here; a
    live pass stamps it live and lets the per-node path carry it.
    """

    def __init__(
        self,
        *,
        db: InfrahubDatabase,
        writer: BulkRecomputeWriter,
        chain: RecomputeChainSubmitter | None,
        merge_source_guard: MergeSourceWriteGuard | None = None,
    ) -> None:
        self._db = db
        self._writer = writer
        self._merge_source_guard = merge_source_guard
        # Holding a chain is what makes a pass coalesced, so there is no second flag to disagree.
        self._chain = chain
        self._origin = NodeMutationOrigin.RECOMPUTE if chain is not None else NodeMutationOrigin.LIVE

    async def dispatch(
        self,
        *,
        writes: list[AttributeValueWrite],
        branch_name: str,
        context: EventContext,
        recompute_depth: int,
    ) -> list[WrittenNode]:
        """Persist ``writes`` and return the nodes whose save changed a value.

        A write whose value already matches the stored one is not in the result, so the caller can
        tell persisted values from no-ops. Nothing is written when the branch no longer exists.
        """
        if not writes:
            return []

        try:
            branch = await registry.get_branch(db=self._db, branch=branch_name)
        except BranchNotFoundError:
            # The branch can be deleted between the reader query and here; nothing to persist then.
            return []
        if self._merge_source_guard is not None and not await self._merge_source_guard.allows_write(
            branch_name=branch_name
        ):
            log.info(f"Skipping the recompute write on {branch_name}: the branch was merged or its merge failed")
            return []
        written = await self._writer.write(
            branch=branch,
            writes=writes,
            context=context,
            origin=self._origin,
        )
        if self._chain is not None:
            await self._chain.submit(written=written, branch=branch_name, context=context, depth=recompute_depth)
        return written


async def build_bulk_recompute_dispatcher(*, schema_branch: SchemaBranch, coalesced: bool) -> BulkRecomputeDispatcher:
    """Wire a bulk recompute dispatcher from the flow-level dependencies.

    Only a coalesced pass drives a next level, and only that chain needs an API client, the
    read-set index and the barrier behind it, so a live pass is not made to build any of them.
    """
    db = await get_database()
    writer = BulkRecomputeWriter(db=db, event_service=await get_event_service())
    chain = await build_recompute_chain(schema_branch=schema_branch, db=db) if coalesced else None
    merge_source_guard = MergeSourceWriteGuard(
        db=db, merge_write_blocker=MergeWriteBlocker(cache=await get_cache()), merge_locker=MergeLocker()
    )
    return BulkRecomputeDispatcher(db=db, writer=writer, chain=chain, merge_source_guard=merge_source_guard)


async def build_recompute_chain(*, schema_branch: SchemaBranch, db: InfrahubDatabase) -> RecomputeChainSubmitter:
    """Wire the submitter that recomputes, as one coalesced pass, the values that read a set of writes."""
    return RecomputeChainSubmitter(
        builder=CoalescedRecomputeBuilder(schema_branch=schema_branch),
        submitter=CoalescedRecomputeSubmitter(workflow=get_workflow()),
        python_resolver=await build_python_target_resolver(db=db),
        barrier=await build_default_branch_barrier(db=db),
    )
