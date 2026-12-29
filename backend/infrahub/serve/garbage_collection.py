"""Keep the garbage collector from visiting the objects that live as long as the process."""

from __future__ import annotations

import gc
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable


class LongLivedObjectFreezer:
    """Exclude the objects that exist now from the garbage collections to come.

    A full collection visits every object, and nearly all of them belong to modules and schemas that stay in memory.
    Python never frees a reference cycle between excluded objects, so a replaced schema stays in memory until
    `refresh` runs again.
    """

    def __init__(self, read_revision: Callable[[], int]) -> None:
        self._read_revision = read_revision
        self._frozen_revision: int | None = None

    def refresh(self) -> bool:
        """Free what is no longer used and exclude the rest, unless the revision is still the same.

        It visits every object once, during which the process does nothing else.
        """
        revision = self._read_revision()
        if revision == self._frozen_revision:
            return False
        gc.unfreeze()
        gc.collect()
        gc.freeze()
        self._frozen_revision = revision
        return True
