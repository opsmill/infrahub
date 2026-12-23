import asyncio

import anyio

from infrahub.core.constants import ValidatorConclusion
from infrahub.core.validators.checks_runner import wait_for_check_run

WAIT_TIMEOUT_SECONDS = 30
DRAIN_TIMEOUT_SECONDS = 0.05
STOP_TIMEOUT_SECONDS = 0.05


async def _never_finish() -> None:
    await asyncio.Event().wait()


async def _check_that_never_finishes() -> ValidatorConclusion:
    await asyncio.Event().wait()
    return ValidatorConclusion.SUCCESS


async def _check_that_ignores_cancellation(release: asyncio.Event) -> ValidatorConclusion:
    while not release.is_set():
        try:
            await release.wait()
        except asyncio.CancelledError:
            continue
    return ValidatorConclusion.SUCCESS


class CancelledWait:
    """Runs the wait in an anyio scope and cancels that scope, which cancels the wait again on every loop pass."""

    def __init__(self, check_run: asyncio.Task[None], checks: list[asyncio.Task[ValidatorConclusion]]) -> None:
        self.scope = anyio.CancelScope()
        self.check_run = check_run
        self.checks = checks
        self.waiter: asyncio.Task[None] | None = None

    async def _wait(self) -> None:
        with self.scope:
            await wait_for_check_run(
                check_run=self.check_run,
                checks=self.checks,
                drain_timeout_seconds=DRAIN_TIMEOUT_SECONDS,
                stop_timeout_seconds=STOP_TIMEOUT_SECONDS,
            )

    async def run(self) -> bool:
        """Return whether the wait ended after its scope was cancelled."""
        self.waiter = asyncio.create_task(self._wait())
        await anyio.wait_all_tasks_blocked()
        self.scope.cancel()
        done, _ = await asyncio.wait([self.waiter], timeout=WAIT_TIMEOUT_SECONDS)
        return done == {self.waiter}

    async def clean_up(self) -> None:
        self.check_run.cancel()
        for check in self.checks:
            check.cancel()
        waiter = [] if self.waiter is None else [self.waiter]
        await asyncio.wait_for(
            asyncio.gather(*waiter, self.check_run, *self.checks, return_exceptions=True), timeout=WAIT_TIMEOUT_SECONDS
        )


async def test_cancelled_wait_stops_the_checks_still_running_at_its_deadline() -> None:
    wait = CancelledWait(
        check_run=asyncio.create_task(_never_finish()), checks=[asyncio.create_task(_check_that_never_finishes())]
    )
    try:
        assert await wait.run()
        assert wait.scope.cancelled_caught
        assert wait.check_run.cancelled()
        assert [check.cancelled() for check in wait.checks] == [True]
    finally:
        await wait.clean_up()


async def test_cancelled_wait_ends_when_a_check_ignores_its_cancellation() -> None:
    release = asyncio.Event()
    wait = CancelledWait(
        check_run=asyncio.create_task(_never_finish()),
        checks=[asyncio.create_task(_check_that_ignores_cancellation(release=release))],
    )
    try:
        assert await wait.run()
        assert wait.scope.cancelled_caught
        assert [check.done() for check in wait.checks] == [False]
    finally:
        release.set()
        await wait.clean_up()
