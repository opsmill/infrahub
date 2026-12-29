from __future__ import annotations

import pickle  # noqa: S403

from infrahub.core.migrations.exceptions import MigrationFailureError
from infrahub.core.rebase.errors import RebaseRolledBackError


def test_error_of_a_rolled_back_rebase_is_a_migration_failure_that_keeps_its_text_in_another_process() -> None:
    message = "Failed to rebase branch 'atlanta'. The rebase was rolled back and the branch is unchanged."
    error = RebaseRolledBackError(message)

    received = pickle.loads(pickle.dumps(error))  # noqa: S301

    assert isinstance(received, MigrationFailureError)
    assert (str(received), received.message, list(received.errors)) == (message, message, [message])
