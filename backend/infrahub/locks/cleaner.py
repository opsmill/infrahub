from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.lock import get_worker_id_from_lock_token
from infrahub.log import get_logger

if TYPE_CHECKING:
    from collections.abc import Collection

    from infrahub.services.adapters.cache import InfrahubCache
    from infrahub.services.protocols import WorkerLiveness

log = get_logger()


class StaleLockCleaner:
    """Drop distributed locks a dead flow left held, sparing those a live worker still holds.

    A hard-killed merge leaks no-TTL distributed locks (diff-update, global graph, global schema)
    that silently block the next merge until the deadlock reaper eventually clears them. Unlike the
    reaper this applies no age threshold: recovery already proves the merge dead. The per-key
    liveness check is what protects a lock legitimately held by a live flow — a running branch-diff
    computation or a schema load on another branch — so those are left untouched.
    """

    def __init__(self, cache: InfrahubCache, worker_liveness: WorkerLiveness) -> None:
        self.cache = cache
        self.worker_liveness = worker_liveness

    async def clear_if_holder_dead(self, keys: list[str]) -> None:
        """Delete each lock key whose holder is not an active worker.

        A key with no token, an unparseable token, or a token naming a live worker is left in place.
        """
        await self.clear_if_holder_inactive(
            keys=keys, active_worker_ids=await self.worker_liveness.list_active_worker_ids()
        )

    async def clear_if_holder_inactive(self, keys: list[str], active_worker_ids: Collection[str]) -> None:
        """Delete each lock key whose holder is not in `active_worker_ids`.

        A key with no token, an unparseable token, or a token naming a worker of `active_worker_ids` is left in place.
        """
        for key in keys:
            token = await self.cache.get(key=key)
            worker_id = get_worker_id_from_lock_token(token)
            if worker_id is None or worker_id in active_worker_ids:
                continue
            await self.cache.delete(key=key)
            log.warning("lock.stale.cleared", key=key, worker_id=worker_id)

    async def clear_if_token_unreadable(self, keys: list[str]) -> None:
        """Delete each lock key whose token names no worker.

        Acquiring a lock always writes a token that names its worker, so such a token was not written by a holder.
        A missing key and a token that names a worker are left in place.
        """
        for key in keys:
            token = await self.cache.get(key=key)
            if token is None or get_worker_id_from_lock_token(token) is not None:
                continue
            await self.cache.delete(key=key)
            log.warning("lock.unreadable.cleared", key=key)
