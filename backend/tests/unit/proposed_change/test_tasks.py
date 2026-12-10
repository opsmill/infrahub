import asyncio

import anyio

from infrahub.proposed_change.tasks import _wait_for_check_run

WAIT_TIMEOUT_SECONDS = 30
DRAIN_TIMEOUT_SECONDS = 0.05


async def _never_finish() -> None:
    await asyncio.Event().wait()


async def test_cancelled_wait_stops_at_its_deadline_when_the_checks_never_finish() -> None:
    check_run = asyncio.create_task(_never_finish())
    scope = anyio.CancelScope()

    async def wait() -> None:
        with scope:
            await _wait_for_check_run(check_run=check_run, drain_timeout_seconds=DRAIN_TIMEOUT_SECONDS)

    waiter = asyncio.create_task(wait())
    try:
        await anyio.wait_all_tasks_blocked()
        # A cancelled anyio scope cancels its task again on every loop pass, as the worker's task group does.
        scope.cancel()
        done, _ = await asyncio.wait([waiter], timeout=WAIT_TIMEOUT_SECONDS)

        assert done == {waiter}
        assert scope.cancelled_caught
        assert not check_run.done()
    finally:
        check_run.cancel()
        await asyncio.wait_for(asyncio.gather(waiter, check_run, return_exceptions=True), timeout=WAIT_TIMEOUT_SECONDS)
