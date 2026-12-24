from __future__ import annotations

from contextlib import contextmanager
from typing import TYPE_CHECKING

from infrahub import config

if TYPE_CHECKING:
    from collections.abc import Generator


@contextmanager
def pinned_grace_period(seconds: int) -> Generator[None]:
    """Hold the grace period of a merge, an apply and a rebase at `seconds` until the block ends, whatever the environment sets.

    Within the grace period after its start, an operation reads as running whatever holds its lock.
    """
    original = config.SETTINGS.main.merge_failure_grace_period_seconds
    config.SETTINGS.main.merge_failure_grace_period_seconds = seconds
    try:
        yield
    finally:
        config.SETTINGS.main.merge_failure_grace_period_seconds = original
