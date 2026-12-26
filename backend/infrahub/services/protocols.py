from __future__ import annotations

from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from infrahub.services.adapters.cache import InfrahubCache


class WorkerLiveness(Protocol):
    async def list_active_worker_ids(self) -> set[str]:
        """Return the ids of the processes that currently report an active heartbeat.

        A process is a worker, or a command that writes a heartbeat because it holds locks while workers run.
        """
        ...


class HeartbeatWriter(Protocol):
    async def write(self, cache: InfrahubCache) -> None:
        """Write the keys that tell the other processes that this process runs.

        The connection is an argument of each call, not of the constructor, because the thread that writes the
        heartbeat creates the connection on its own event loop and replaces it after a write that failed.

        Args:
            cache: Cache connection to write through, created on the event loop that awaits this call.

        """
        ...


class InfrahubLogger(Protocol):
    def debug(self, event: str | None = None, *args: Any, **kw: Any) -> Any:
        """Send a debug event."""

    def info(self, event: str | None = None, *args: Any, **kw: Any) -> Any:
        """Send an info event."""

    def warning(self, event: str | None = None, *args: Any, **kw: Any) -> Any:
        """Send a warning event."""

    def error(self, event: str | None = None, *args: Any, **kw: Any) -> Any:
        """Send an error event."""

    def critical(self, event: str | None = None, *args: Any, **kw: Any) -> Any:
        """Send a critical event."""

    def exception(self, event: str | None = None, *args: Any, **kw: Any) -> Any:
        """Send an exception event."""
