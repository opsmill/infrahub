from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING

from infrahub.core.schema_change.constants import SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE
from infrahub.core.schema_change.staging.apply_write_blocker import StagedApplyProtectionState
from infrahub.core.timestamp import Timestamp
from infrahub.lock import get_lock_cache_key, get_requested_at_from_lock_token, get_worker_id_from_lock_token

if TYPE_CHECKING:
    from collections.abc import Collection

    from infrahub.core.schema_change.staging.apply_write_blocker import StagedApplyWriteBlocker
    from infrahub.services.adapters.cache import InfrahubCache
    from infrahub.services.protocols import WorkerLiveness


class StagedApplyState(Enum):
    NONE = "none"
    RUNNING = "running"
    STOPPED = "stopped"
    """The worker that holds the lock of the apply is not active, or the apply failed without a complete rollback."""

    STOPPED_WITHOUT_LOCK = "stopped_without_lock"
    """No worker holds the lock of the apply, so its recovery must be forced."""

    LEFT_RUNNING = "left_running"
    """The application of an apply is running while the caller holds the lock of the apply, so no worker runs it."""

    LOCK_LEFT = "lock_left"
    """No application of an apply is running, and a worker that is not active holds the lock of the apply."""


@dataclass(frozen=True)
class ApplyLockHolder:
    """The worker named in the token of the apply lock of a branch, and when it asked for the lock."""

    worker_id: str
    requested_at: Timestamp | None
    """None when the token holds no readable time."""

    def has_stopped(self, *, active_worker_ids: Collection[str], now: Timestamp, grace_period_seconds: int) -> bool:
        """Whether the holder is not an active worker, once the grace period after it asked for the lock has passed.

        A worker that just started may not have reported its first heartbeat yet, so a lock asked for within the grace
        period, or at a time that the token does not tell, does not show a stopped worker.
        """
        if self.requested_at is None or self.requested_at.add(seconds=grace_period_seconds) >= now:
            return False
        return self.worker_id not in active_worker_ids


async def read_apply_lock_holder(*, cache: InfrahubCache, branch: str) -> ApplyLockHolder | None:
    """Return the holder of the apply lock of the branch, or none when the lock is absent or its token names no worker."""
    token = await cache.get(key=get_lock_cache_key(name=branch, namespace=SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE))
    worker_id = get_worker_id_from_lock_token(token)
    if worker_id is None:
        return None
    requested_at = get_requested_at_from_lock_token(token)
    return ApplyLockHolder(
        worker_id=worker_id, requested_at=Timestamp(requested_at.isoformat()) if requested_at is not None else None
    )


def describe_running_apply(*, branch_name: str) -> str:
    """Return the refusal of a request on the staged schema change of a branch while an apply of it runs."""
    return f"An apply of the schema change staged on branch '{branch_name}' is running."


def describe_stopped_apply_without_lock(*, branch_name: str) -> str:
    """Return the refusal of a request on a branch whose apply stopped while no worker holds its lock."""
    return (
        f"An apply of the schema change staged on branch '{branch_name}' stopped before it ended, "
        f"and no worker holds its lock. Run 'infrahub recover apply {branch_name} --force' to roll it back."
    )


def describe_unfinished_apply(*, branch_name: str, state: StagedApplyState) -> str | None:
    """Return why the state of an apply refuses a request on the staged schema change of a branch, or none when it refuses nothing."""
    match state:
        case StagedApplyState.NONE:
            return None
        case StagedApplyState.RUNNING:
            return describe_running_apply(branch_name=branch_name)
        case StagedApplyState.STOPPED:
            return (
                f"An apply of the schema change staged on branch '{branch_name}' stopped before it ended. "
                f"Run 'infrahub recover apply {branch_name}' to roll it back."
            )
        case StagedApplyState.STOPPED_WITHOUT_LOCK:
            return describe_stopped_apply_without_lock(branch_name=branch_name)
        case StagedApplyState.LEFT_RUNNING:
            return (
                f"An earlier apply of the schema change staged on branch '{branch_name}' is still recorded as "
                f"running, but it no longer holds the lock of the apply. Run 'infrahub recover apply {branch_name} "
                "--force' to roll it back."
            )
        case StagedApplyState.LOCK_LEFT:
            return (
                f"A worker that stopped still holds the lock of the apply of the schema change staged on branch "
                f"'{branch_name}'. Wait until the lock cleanup task deletes the lock, or run "
                f"'infrahub recover apply {branch_name}' to clear it now."
            )


class StagedApplyStateReader:
    """Tells whether the apply of the staged schema change of a branch runs, or stopped with its worker."""

    def __init__(
        self,
        *,
        cache: InfrahubCache,
        write_blocker: StagedApplyWriteBlocker,
        worker_liveness: WorkerLiveness,
        grace_period_seconds: int,
    ) -> None:
        self.cache = cache
        self.write_blocker = write_blocker
        self.worker_liveness = worker_liveness
        self.grace_period_seconds = grace_period_seconds

    async def read(
        self, *, branch: str, running_apply_started_at: Timestamp | None, now: Timestamp
    ) -> StagedApplyState:
        """Return the state of the apply of the staged schema change of a branch.

        An apply that failed without a complete rollback, or whose worker the detection found stopped, blocks its branch
        until its recovery, and reads as stopped. Otherwise an apply stopped when its records are still running, the
        grace period since it started has passed, and no active worker holds the apply lock of the branch; a lock that
        is absent or whose token cannot be read is held by no worker. With no running application, a lock that a
        worker that is not active holds past the grace period is left by a worker that stopped.

        Args:
            running_apply_started_at: The time of the running application of an apply of the staged schema change, or
                none when no application of it is running.
            now: The time to measure the grace period against.

        Raises:
            MalformedStagedApplyProtectionError: When the apply protection of the branch holds a value that cannot be
                parsed.

        """
        if await self.write_blocker.get(branch=branch) == StagedApplyProtectionState.APPLY_FAILED:
            return StagedApplyState.STOPPED
        holder = await read_apply_lock_holder(cache=self.cache, branch=branch)
        if running_apply_started_at is None:
            return await self._read_without_application(holder=holder, now=now)
        # A worker that just started may not have reported its first heartbeat yet.
        if running_apply_started_at.add(seconds=self.grace_period_seconds) >= now:
            return StagedApplyState.RUNNING
        if holder is None:
            return StagedApplyState.STOPPED_WITHOUT_LOCK
        if holder.worker_id in await self.worker_liveness.list_active_worker_ids():
            return StagedApplyState.RUNNING
        return StagedApplyState.STOPPED

    async def _read_without_application(self, *, holder: ApplyLockHolder | None, now: Timestamp) -> StagedApplyState:
        if holder is None:
            return StagedApplyState.NONE
        if holder.has_stopped(
            active_worker_ids=await self.worker_liveness.list_active_worker_ids(),
            now=now,
            grace_period_seconds=self.grace_period_seconds,
        ):
            return StagedApplyState.LOCK_LEFT
        return StagedApplyState.RUNNING
