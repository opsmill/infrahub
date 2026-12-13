from __future__ import annotations

from enum import Enum
from typing import TYPE_CHECKING

from infrahub.core.schema_change.constants import SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE
from infrahub.lock import get_lock_cache_key, get_worker_id_from_lock_token

if TYPE_CHECKING:
    from infrahub.core.timestamp import Timestamp
    from infrahub.services.adapters.cache import InfrahubCache
    from infrahub.services.protocols import WorkerLiveness


class StagedApplyState(Enum):
    NONE = "none"
    RUNNING = "running"
    STOPPED = "stopped"


class StagedApplyStateReader:
    """Tells whether the apply of the staged schema change of a branch runs, or stopped with its worker."""

    def __init__(self, *, cache: InfrahubCache, worker_liveness: WorkerLiveness, grace_period_seconds: int) -> None:
        self.cache = cache
        self.worker_liveness = worker_liveness
        self.grace_period_seconds = grace_period_seconds

    async def read(
        self, *, branch: str, running_apply_started_at: Timestamp | None, now: Timestamp
    ) -> StagedApplyState:
        """Return the state of the apply of the staged schema change of a branch.

        An apply stopped when its records are still running, the grace period since it started has passed, and no
        active worker holds the apply lock of the branch. A lock that is absent or whose token cannot be read counts
        as held by no worker.

        Args:
            branch: The branch that the schema change is staged on.
            running_apply_started_at: The time of the running application of an apply of the staged schema change, or
                none when no application of it is running.
            now: The time to measure the grace period against.

        """
        if running_apply_started_at is None:
            return StagedApplyState.NONE
        # A worker that just started may not have reported its first heartbeat yet.
        if running_apply_started_at.add(seconds=self.grace_period_seconds) >= now:
            return StagedApplyState.RUNNING
        holder_worker_id = get_worker_id_from_lock_token(
            await self.cache.get(
                key=get_lock_cache_key(name=branch, namespace=SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE)
            )
        )
        if holder_worker_id is not None and holder_worker_id in await self.worker_liveness.list_active_worker_ids():
            return StagedApplyState.RUNNING
        return StagedApplyState.STOPPED
