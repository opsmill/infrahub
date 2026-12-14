from __future__ import annotations

import time
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING

from infrahub.core.constants import SYSTEM_USER_ID
from infrahub.core.query.rollback import RollbackScope
from infrahub.core.schema_change.application_runner import error_text
from infrahub.core.schema_change.constants import (
    SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE,
    SCHEMA_CHANGE_STAGED_APPLY_RECOVERY_LOCK_ABSENT_ERROR,
    SCHEMA_CHANGE_STAGED_APPLY_RECOVERY_MIGRATION_UNFINISHED_ERROR,
    SCHEMA_CHANGE_STAGED_APPLY_STOPPED_ERROR,
    SCHEMA_CHANGE_STAGED_IMPACT_LOCK_NAMESPACE,
)
from infrahub.core.schema_change.staging.apply_state import StagedApplyState
from infrahub.lock import GLOBAL_SCHEMA_LOCK, LOCK_PREFIX, get_lock_cache_key
from infrahub.log import get_logger

if TYPE_CHECKING:
    from collections.abc import Callable

    from infrahub.core.merge.schema_realigner import DestinationSchemaRealigner
    from infrahub.core.rollback import GraphRollbacker
    from infrahub.core.schema_change.protocols import ApplyStateReader, BranchStateReader
    from infrahub.core.schema_change.repository import RunningStagedApply, SchemaChangeRepository
    from infrahub.core.timestamp import Timestamp
    from infrahub.locks.cleaner import StaleLockCleaner

log = get_logger()


class StagedApplyRecoveryOutcome(Enum):
    RECOVERABLE = "recoverable"
    """A preview found the apply stopped, and a recovery would roll it back."""

    RECOVERED = "recovered"
    REFUSED = "refused"
    """The apply stopped, but a worker may still write for it, so it is recovered only with force."""

    FAILED = "failed"


@dataclass(frozen=True)
class StagedApplyRecoveryReport:
    """What a preview or a recovery found or did for one apply whose worker stopped."""

    branch: str
    schema_change_id: str
    application_id: str
    at: Timestamp
    """The timestamp of the step of the apply, at which the recovery rolls back the writes on the branch."""

    outcome: StagedApplyRecoveryOutcome
    error: str | None
    """Why the recovery was refused or failed; none otherwise."""


class StagedApplyRecoverer:
    """Rolls back the applies of staged schema changes whose worker stopped, and ends their records as failed.

    The schema change of each apply stays staged, so the schema owner can apply it again. Each step can run again, so
    a second run after one that stopped part way completes it.
    """

    def __init__(
        self,
        *,
        repository: SchemaChangeRepository,
        state_reader: ApplyStateReader,
        branch_reader: BranchStateReader,
        rollbacker: GraphRollbacker,
        schema_realigner: DestinationSchemaRealigner,
        lock_cleaner: StaleLockCleaner,
        clock: Callable[[], Timestamp],
    ) -> None:
        self.repository = repository
        self.state_reader = state_reader
        self.branch_reader = branch_reader
        self.rollbacker = rollbacker
        self.schema_realigner = schema_realigner
        self.lock_cleaner = lock_cleaner
        self.clock = clock

    async def preview(self, *, branch_name: str | None, force: bool) -> list[StagedApplyRecoveryReport]:
        """Return one report for each stopped apply that a recovery would roll back or refuse, and write nothing.

        Args:
            branch_name: The branch whose apply to recover; none for every branch.
            force: Whether to recover an apply that no worker holds the lock of, or whose migration is waiting or
                running.

        """
        return [
            _report(
                apply=apply,
                outcome=StagedApplyRecoveryOutcome.RECOVERABLE
                if refusal is None
                else StagedApplyRecoveryOutcome.REFUSED,
                error=refusal,
            )
            for apply, refusal in await self._find_stopped(branch_name=branch_name, force=force)
        ]

    async def recover(self, *, branch_name: str | None, force: bool) -> list[StagedApplyRecoveryReport]:
        """Roll back each stopped apply that is not refused, end its records as failed, and clear the locks it left.

        Args:
            branch_name: The branch whose apply to recover; none for every branch.
            force: Whether to recover an apply that no worker holds the lock of, or whose migration is waiting or
                running.

        Returns:
            One report for each stopped apply, with the error of a recovery that was refused or failed; an empty list
            when no apply stopped.

        """
        reports: list[StagedApplyRecoveryReport] = []
        for apply, refusal in await self._find_stopped(branch_name=branch_name, force=force):
            if refusal is not None:
                reports.append(_report(apply=apply, outcome=StagedApplyRecoveryOutcome.REFUSED, error=refusal))
                continue
            reports.append(await self._recover_one(apply=apply))
        return reports

    async def _find_stopped(
        self, *, branch_name: str | None, force: bool
    ) -> list[tuple[RunningStagedApply, str | None]]:
        """Return each running apply whose worker stopped, with the refusal of its recovery, or none when it can be recovered."""
        now = self.clock()
        stopped: list[tuple[RunningStagedApply, str | None]] = []
        for apply in await self.repository.list_running_staged_applies(branch=branch_name):
            state = await self.state_reader.read(
                branch=apply.branch, running_apply_started_at=apply.started_at, now=now
            )
            match state:
                case StagedApplyState.NONE | StagedApplyState.RUNNING | StagedApplyState.LEFT_RUNNING:
                    continue
                case StagedApplyState.STOPPED_WITHOUT_LOCK if not force:
                    stopped.append((apply, SCHEMA_CHANGE_STAGED_APPLY_RECOVERY_LOCK_ABSENT_ERROR))
                case StagedApplyState.STOPPED | StagedApplyState.STOPPED_WITHOUT_LOCK:
                    if apply.has_unfinished_migration and not force:
                        stopped.append((apply, SCHEMA_CHANGE_STAGED_APPLY_RECOVERY_MIGRATION_UNFINISHED_ERROR))
                    else:
                        stopped.append((apply, None))
        return stopped

    async def _recover_one(self, apply: RunningStagedApply) -> StagedApplyRecoveryReport:
        log.info(
            "schema_change.staged_apply.recovery.started",
            branch=apply.branch,
            schema_change_id=apply.schema_change_id,
            application_id=apply.application_id,
            at=apply.at.to_string(),
        )
        started_at = time.monotonic()
        try:
            branch = await self.branch_reader.get_branch(name=apply.branch)
            await self.rollbacker.rollback(target_branch=branch, ats=[apply.at], scope=RollbackScope.AT_TIMESTAMP)
            await self.schema_realigner.realign(
                branch_name=apply.branch,
                captured_schema_changed_at=apply.branch_schema_changed_at.to_string()
                if apply.branch_schema_changed_at is not None
                else None,
            )
            await self.lock_cleaner.clear_if_holder_dead(keys=_lock_keys(branch_name=apply.branch))
            # The application is ended last, because a run that stops before it finds the apply again.
            await self.repository.mark_stopped_apply_failed(
                application_id=apply.application_id,
                error=SCHEMA_CHANGE_STAGED_APPLY_STOPPED_ERROR,
                user_id=SYSTEM_USER_ID,
            )
        # Each apply is recovered on its own, and the rollback, the realignment and the writes raise many types; the
        # failure is reported for this apply and the others are still recovered.
        except Exception as exc:
            log.error(
                "schema_change.staged_apply.recovery.failed",
                branch=apply.branch,
                application_id=apply.application_id,
                error=str(exc),
                exc_info=True,
            )
            return _report(apply=apply, outcome=StagedApplyRecoveryOutcome.FAILED, error=error_text(exc))

        log.info(
            "schema_change.staged_apply.recovery.completed",
            branch=apply.branch,
            application_id=apply.application_id,
            duration_ms=int((time.monotonic() - started_at) * 1000),
        )
        return _report(apply=apply, outcome=StagedApplyRecoveryOutcome.RECOVERED, error=None)


def _lock_keys(branch_name: str) -> list[str]:
    """Return the cache keys of the locks that an apply of the branch holds until it ends."""
    return [
        get_lock_cache_key(name=branch_name, namespace=SCHEMA_CHANGE_STAGED_IMPACT_LOCK_NAMESPACE),
        get_lock_cache_key(name=branch_name, namespace=SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE),
        f"{LOCK_PREFIX}.{GLOBAL_SCHEMA_LOCK}",
    ]


def _report(
    apply: RunningStagedApply, outcome: StagedApplyRecoveryOutcome, error: str | None
) -> StagedApplyRecoveryReport:
    return StagedApplyRecoveryReport(
        branch=apply.branch,
        schema_change_id=apply.schema_change_id,
        application_id=apply.application_id,
        at=apply.at,
        outcome=outcome,
        error=error,
    )
