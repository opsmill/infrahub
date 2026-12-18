"""Persist recomputed derived values and chain the next coalesced level."""

from __future__ import annotations

import asyncio
import time
from typing import TYPE_CHECKING

from infrahub import lock
from infrahub.core.merge.builder import build_default_branch_barrier
from infrahub.core.merge.python_target_sources import build_python_target_resolver
from infrahub.core.merge.recompute_coalescing import (
    CoalescedRecomputeBuilder,
    CoalescedRecomputeSubmitter,
    RecomputeChainSubmitter,
)
from infrahub.core.merge.source_write_lock import MergeSourceWriteLock
from infrahub.core.merge.write_blocker import MergeWriteBlocker
from infrahub.core.recompute.bulk_write import BulkRecomputeWriter
from infrahub.core.recompute.merge_gate import (
    MERGE_WAIT_LIMIT_SECONDS,
    MERGE_WAIT_POLL_INTERVAL_SECONDS,
    MergeSourceWriteGate,
)
from infrahub.core.registry import registry
from infrahub.events.constants import NodeMutationOrigin
from infrahub.exceptions import BranchNotFoundError
from infrahub.workers.dependencies import get_cache, get_database, get_event_service, get_workflow

if TYPE_CHECKING:
    from infrahub.core.recompute.bulk_write import AttributeValueWrite, WrittenNode
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase
    from infrahub.events.models import EventContext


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
    ) -> None:
        self._db = db
        self._writer = writer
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
    merge_gate = MergeSourceWriteGate(
        db=db,
        merge_write_blocker=MergeWriteBlocker(cache=await get_cache()),
        write_lock=MergeSourceWriteLock(lock_registry=lock.registry),
        sleep=asyncio.sleep,
        clock=time.monotonic,
        poll_interval_seconds=MERGE_WAIT_POLL_INTERVAL_SECONDS,
        max_wait_seconds=MERGE_WAIT_LIMIT_SECONDS,
    )
    writer = BulkRecomputeWriter(db=db, event_service=await get_event_service(), merge_gate=merge_gate)
    chain = None
    if coalesced:
        chain = RecomputeChainSubmitter(
            builder=CoalescedRecomputeBuilder(schema_branch=schema_branch),
            submitter=CoalescedRecomputeSubmitter(workflow=get_workflow()),
            python_resolver=await build_python_target_resolver(db=db),
            barrier=await build_default_branch_barrier(db=db),
        )
    return BulkRecomputeDispatcher(db=db, writer=writer, chain=chain)
