from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING

from infrahub.core.schema_change.constants import SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE
from infrahub.core.timestamp import Timestamp
from infrahub.lock import get_lock_cache_key, get_requested_at_from_lock_token, get_worker_id_from_lock_token

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from infrahub.lock import InfrahubLockRegistry
    from infrahub.services.adapters.cache import InfrahubCache
    from infrahub.services.protocols import WorkerLiveness


class StagedApplyLockStatus(Enum):
    ABSENT = "absent"
    """No worker holds the lock: it is absent, or its token names no worker."""

    HELD = "held"
    """An active worker holds the lock, or its holder asked for it less than the grace period ago or at a time that the
    token does not tell."""

    LEFT = "left"
    """A worker that is not active holds the lock, and asked for it more than the grace period ago."""


@dataclass(frozen=True)
class StagedApplyLock:
    """The apply lock of a branch, with the worker that its token names."""

    status: StagedApplyLockStatus
    worker_id: str | None
    """None when the lock is absent."""


@dataclass(frozen=True)
class _LockHolder:
    worker_id: str
    requested_at: Timestamp | None


class StagedApplyLockReader:
    """Reads the apply lock of the staged schema change of a branch, and tells whether a worker that stopped left it.

    The worker named in the token of the lock asked for it at the time that the token holds, which no renewal changes. A
    worker that just started may not have reported its first heartbeat yet, so a holder is found stopped only once the
    grace period after that time has passed.
    """

    def __init__(
        self,
        *,
        cache: InfrahubCache,
        lock_registry: InfrahubLockRegistry,
        worker_liveness: WorkerLiveness,
        grace_period_seconds: int,
        clock: Callable[[], Timestamp],
    ) -> None:
        self.cache = cache
        self.lock_registry = lock_registry
        self.worker_liveness = worker_liveness
        self.grace_period_seconds = grace_period_seconds
        self.clock = clock

    def is_held_by_current_task(self, *, branch: str) -> bool:
        """Whether the task that calls this holds the apply lock of the branch; it never waits for the lock."""
        lock = self.lock_registry.get_existing(name=branch, namespace=SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE)
        return lock is not None and lock.is_held_by_current_task()

    def is_in_grace_period(self, *, since: Timestamp) -> bool:
        """Whether the grace period after `since` has not passed yet."""
        return since.add(seconds=self.grace_period_seconds) >= self.clock()

    def cache_key(self, *, branch: str) -> str:
        """Return the cache key under which the apply lock of the branch stores its token."""
        return get_lock_cache_key(name=branch, namespace=SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE)

    async def read(self, *, branch: str) -> StagedApplyLock:
        """Return the apply lock of the branch."""
        return (await self.read_each(branches=[branch]))[branch]

    async def read_each(self, *, branches: Sequence[str]) -> dict[str, StagedApplyLock]:
        """Return the apply lock of each branch, by branch; the active workers are listed at most once."""
        if not branches:
            return {}
        tokens = await self.cache.get_values(keys=[self.cache_key(branch=branch) for branch in branches])
        holders = {branch: _parse_token(token) for branch, token in zip(branches, tokens, strict=True)}
        past_grace_period = {
            branch
            for branch, holder in holders.items()
            if holder is not None
            and holder.requested_at is not None
            and not self.is_in_grace_period(since=holder.requested_at)
        }
        active_worker_ids = await self.worker_liveness.list_active_worker_ids() if past_grace_period else set()
        return {
            branch: _describe_lock(
                holder=holder, is_past_grace_period=branch in past_grace_period, active_worker_ids=active_worker_ids
            )
            for branch, holder in holders.items()
        }

    async def list_locked_branches(self) -> list[str]:
        """Return the name of each branch whose apply lock has a key in the cache, whatever its token."""
        prefix = self.cache_key(branch="")
        keys = await self.cache.list_keys(filter_pattern=f"{prefix}*")
        return sorted(key.removeprefix(prefix) for key in keys)


def _parse_token(token: str | None) -> _LockHolder | None:
    worker_id = get_worker_id_from_lock_token(token)
    if worker_id is None:
        return None
    requested_at = get_requested_at_from_lock_token(token)
    return _LockHolder(
        worker_id=worker_id, requested_at=Timestamp(requested_at.isoformat()) if requested_at is not None else None
    )


def _describe_lock(
    holder: _LockHolder | None, is_past_grace_period: bool, active_worker_ids: set[str]
) -> StagedApplyLock:
    if holder is None:
        return StagedApplyLock(status=StagedApplyLockStatus.ABSENT, worker_id=None)
    if is_past_grace_period and holder.worker_id not in active_worker_ids:
        return StagedApplyLock(status=StagedApplyLockStatus.LEFT, worker_id=holder.worker_id)
    return StagedApplyLock(status=StagedApplyLockStatus.HELD, worker_id=holder.worker_id)
