from __future__ import annotations

from contextlib import contextmanager
from typing import TYPE_CHECKING

from infrahub import lock

if TYPE_CHECKING:
    from collections.abc import Generator


@contextmanager
def lock_registry_restored() -> Generator[None]:
    """Put the lock registry back after the block, because the application startup connects it to Redis."""
    registry_before = lock.registry
    try:
        yield
    finally:
        lock.registry = registry_before
