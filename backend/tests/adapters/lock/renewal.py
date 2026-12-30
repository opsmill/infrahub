from __future__ import annotations

import asyncio

GATE_TIMEOUT_SECONDS = 30
WAIT = "wait"
RENEW = "renew"


class CancellingWait:
    """Records each wait between two renewals in the journal, and raises a cancellation at the given wait."""

    def __init__(self, *, journal: list[str], cancel_at: int) -> None:
        self.journal = journal
        self.cancel_at = cancel_at
        self.delays: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.journal.append(WAIT)
        self.delays.append(seconds)
        if len(self.delays) == self.cancel_at:
            raise asyncio.CancelledError


class GatedWait:
    """Holds each wait between two renewals until the test allows the next renewal."""

    def __init__(self) -> None:
        self._reached: asyncio.Queue[float] = asyncio.Queue()
        self._allowed = asyncio.Semaphore(0)

    async def __call__(self, seconds: float) -> None:
        self._reached.put_nowait(seconds)
        await self._allowed.acquire()

    async def next_wait(self) -> float:
        """Return the delay of the next wait, once the renewal loop reaches it."""
        return await asyncio.wait_for(self._reached.get(), timeout=GATE_TIMEOUT_SECONDS)

    def allow_renewal(self) -> None:
        self._allowed.release()


class RecordingRenewal:
    """Records each renewal in the journal."""

    def __init__(self, *, journal: list[str]) -> None:
        self.journal = journal

    async def __call__(self) -> None:
        self.journal.append(RENEW)


class FailingRenewal(RecordingRenewal):
    """Records each renewal in the journal, then raises the error it was built with."""

    def __init__(self, *, journal: list[str], error: Exception) -> None:
        super().__init__(journal=journal)
        self.error = error

    async def __call__(self) -> None:
        await super().__call__()
        raise self.error
