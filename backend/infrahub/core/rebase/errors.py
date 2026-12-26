from __future__ import annotations

from infrahub.core.migrations.exceptions import MigrationFailureError


class RebaseRolledBackError(MigrationFailureError):
    """A rebase failed after its first write to the graph, and its branch is as it was before the rebase."""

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
