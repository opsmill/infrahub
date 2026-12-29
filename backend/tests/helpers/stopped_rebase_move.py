from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

import pytest
from neo4j.exceptions import Neo4jError

from infrahub.core.constants.database import DatabaseEdgeType
from infrahub.core.rebase.graph_rebaser import BranchGraphRebaser
from infrahub.core.rebase.state_store import RebaseBranchStateStore
from infrahub.core.registry import registry
from infrahub.core.timestamp import Timestamp
from tests.helpers.blocked_transactions import wait_for_a_blocked_transaction

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Awaitable, Callable

    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase

STOPPED_MOVE_DEADLINE_SECONDS = 30
"""How long a pass that waited for a lock may take to end once its transaction is terminated."""

STOPPED_PASS_BATCH_SIZE = 2
"""The number of edges in each batch of a pass that is stopped once its first batch has committed."""

NBR_EDGES_OF_THE_FIRST_BATCH = STOPPED_PASS_BATCH_SIZE
"""The edges that a pass stopped after its first batch has changed."""

FIRST_EDGE_TYPE_AFTER_THE_FIRST_BATCH = DatabaseEdgeType.HAS_ATTRIBUTE
"""A pass reads the `IS_PART_OF` edges first, so with two `IS_PART_OF` edges it reaches an edge of this type in its second batch."""


@asynccontextmanager
async def hold_write_locks_on_branch_edges(
    *, db: InfrahubDatabase, branch_name: str, edge_type: DatabaseEdgeType
) -> AsyncGenerator[None]:
    """Hold a write lock on each edge of one type of a branch until the block ends.

    A statement that writes one of these edges in another session waits for the end of the block. The edges keep
    their properties.
    """
    async with db.start_session() as session_db, session_db.start_transaction() as holding_db:
        await holding_db.execute_query(
            query=f"""
            MATCH ()-[r:{edge_type.value}]->()
            WHERE r.branch = $branch_name
            SET r.branch = r.branch
            """,
            params={"branch_name": branch_name},
            name="test_hold_write_locks_on_branch_edges",
        )
        yield


async def terminate_transactions_that_wait_for_a_lock(*, db: InfrahubDatabase) -> None:
    """Terminate each transaction that waits for a lock, with the transaction that started it, once one waits.

    Raises:
        AssertionError: When no transaction waits for a lock.

    """
    await wait_for_a_blocked_transaction(db=db)
    results = await db.execute_query(
        query="""
        SHOW TRANSACTIONS YIELD transactionId, outerTransactionId, status
        WHERE status STARTS WITH 'Blocked'
        RETURN transactionId AS transaction_id, outerTransactionId AS outer_transaction_id
        """,
        name="test_transactions_that_wait_for_a_lock",
    )
    transaction_ids = sorted(
        {
            transaction_id
            for result in results
            for transaction_id in (result.get("transaction_id"), result.get("outer_transaction_id"))
            if transaction_id
        }
    )
    await db.execute_query(
        query="TERMINATE TRANSACTIONS $transaction_ids",
        params={"transaction_ids": transaction_ids},
        name="test_terminate_transactions_that_wait_for_a_lock",
    )


async def _stop_pass_after_its_first_batch(
    *, db: InfrahubDatabase, branch: Branch, run_pass: Callable[[BranchGraphRebaser], Awaitable[int]]
) -> None:
    """Run one pass over the edges of a branch in batches of 2 edges, and stop it once its first batch has committed.

    The pass runs in its own session, waits for a lock that this function holds on the edges of the type that it reads
    second, and is terminated while it waits, as when its worker stops.
    """
    async with db.start_session() as pass_db:
        graph_rebaser = BranchGraphRebaser(db=pass_db, batch_size=STOPPED_PASS_BATCH_SIZE)
        async with hold_write_locks_on_branch_edges(
            db=db, branch_name=branch.name, edge_type=FIRST_EDGE_TYPE_AFTER_THE_FIRST_BATCH
        ):
            stopped_pass = asyncio.ensure_future(run_pass(graph_rebaser))
            try:
                await terminate_transactions_that_wait_for_a_lock(db=db)
                with pytest.raises(Neo4jError, match=r"The transaction has been terminated\."):
                    await asyncio.wait_for(stopped_pass, timeout=STOPPED_MOVE_DEADLINE_SECONDS)
            finally:
                stopped_pass.cancel()
                await asyncio.wait([stopped_pass], timeout=STOPPED_MOVE_DEADLINE_SECONDS)


async def stop_move_after_its_first_batch(*, db: InfrahubDatabase, branch: Branch, at: Timestamp) -> None:
    """Run the move of the edges of a branch in batches of 2 edges, and stop it once its first batch has committed.

    The branch must hold at least 2 `IS_PART_OF` edges that the move selects, and one edge of the type that the move
    reads next.
    """
    await _stop_pass_after_its_first_batch(
        db=db, branch=branch, run_pass=lambda graph_rebaser: graph_rebaser.move(branch=branch, at=at)
    )


async def stop_restore_after_its_first_batch(*, db: InfrahubDatabase, branch: Branch) -> None:
    """Run the restore of the start times of a branch in batches of 2 edges, and stop it once its first batch has committed.

    The branch must hold at least 2 `IS_PART_OF` edges with a stored start time, and one edge of the type that the
    restore reads next.
    """
    await _stop_pass_after_its_first_batch(
        db=db, branch=branch, run_pass=lambda graph_rebaser: graph_rebaser.restore(branch=branch)
    )


async def stop_removal_after_its_first_batch(*, db: InfrahubDatabase, branch: Branch) -> None:
    """Run the removal of the stored start times of a branch in batches of 2 edges, and stop it once its first batch has committed.

    The branch must hold at least 2 `IS_PART_OF` edges with a stored start time, and one edge of the type that the
    removal reads next.
    """
    await _stop_pass_after_its_first_batch(
        db=db, branch=branch, run_pass=lambda graph_rebaser: graph_rebaser.remove_start_times(branch=branch)
    )


async def stop_rebase_after_the_first_batch_of_its_move(db: InfrahubDatabase, branch: Branch) -> None:
    """Leave the branch as a rebase that stopped once the first batch of its move had committed.

    The branch has the status `NEED_REBASE`, holds the start time of the rebase, and has not moved to the rebase time.
    The branch must hold the edges that a move stopped after its first batch needs.
    """
    await RebaseBranchStateStore(db=db, branch_registry=registry).start(branch=branch, at=Timestamp())
    await stop_move_after_its_first_batch(db=db, branch=branch, at=Timestamp())
