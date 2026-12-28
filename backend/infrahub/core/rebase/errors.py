from __future__ import annotations

from infrahub.core.migrations.exceptions import MigrationFailureError


class RebaseFailedAfterFirstWriteError(MigrationFailureError):
    """A rebase failed after its first write to the graph."""

    def __init__(self, message: str) -> None:
        """Build the error.

        Args:
            message: What failed, then what the user does next; it must hold no value of a node and no message of the
                database.

        """
        super().__init__(errors=[message])
        self.message = message
        # The parent class leaves the arguments empty, and an exception takes its text and its copy in another process from them.
        self.args = (message,)


class RebaseRolledBackError(RebaseFailedAfterFirstWriteError):
    """A rebase failed after its first write to the graph, and its branch is as it was before the rebase."""


class RebaseEndedByAnotherWorkerError(RebaseFailedAfterFirstWriteError):
    """Another worker ended a rebase while it ran, so its branch can hold a part of what the rebase wrote."""
