from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from infrahub.database import InfrahubDatabase

BLOCKED_TRANSACTION_MAX_POLLS = 200
BLOCKED_TRANSACTION_POLL_SECONDS = 0.05


async def wait_for_a_blocked_transaction(*, db: InfrahubDatabase) -> None:
    """Return once a transaction of the database waits for a lock that another transaction holds.

    Raises:
        AssertionError: When no transaction waits for a lock after every poll.

    """
    for _ in range(BLOCKED_TRANSACTION_MAX_POLLS):
        results = await db.execute_query(
            query="""
            SHOW TRANSACTIONS YIELD status
            WHERE status STARTS WITH 'Blocked'
            RETURN count(*) AS nbr_blocked
            """,
            name="test_blocked_transactions",
        )
        if int(results[0].get("nbr_blocked")) > 0:
            return
        await asyncio.sleep(BLOCKED_TRANSACTION_POLL_SECONDS)
    raise AssertionError("No transaction waited for a lock")
