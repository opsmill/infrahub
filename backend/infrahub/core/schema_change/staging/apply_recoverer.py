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
    SCHEMA_CHANGE_STAGED_APPLY_RECOVERY_ALREADY_ENDED_ERROR,
    SCHEMA_CHANGE_STAGED_APPLY_RECOVERY_LOCK_ABSENT_ERROR,
    SCHEMA_CHANGE_STAGED_APPLY_RECOVERY_MIGRATION_UNFINISHED_ERROR,
    SCHEMA_CHANGE_STAGED_APPLY_RECOVERY_RECORDS_FAILED_ERROR,
    SCHEMA_CHANGE_STAGED_APPLY_RECOVERY_STEP_FAILED_ERROR,
    SCHEMA_CHANGE_STAGED_APPLY_STOPPED_ERROR,
    SCHEMA_CHANGE_STAGED_IMPACT_LOCK_NAMESPACE,
)
from infrahub.core.schema_change.staging.apply_state import StagedApplyState
from infrahub.lock import GLOBAL_SCHEMA_LOCK, get_lock_cache_key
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


class StagedApplyRecoveryStep(Enum):
    """The steps of the recovery of one apply, in their order; each value names the step in the error of a failure."""

    BRANCH_READ = "read of the branch"
    ROLLBACK = "rollback of the writes of the apply"
    REALIGNMENT = "restore of the schema hash of the branch"
    LOCK_CLEARING = "clearing of the locks of the apply"
    RECORDS_UPDATE = "update of the records of the apply"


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

    def __post_init__(self) -> None:
        holds_an_error = self.outcome in {StagedApplyRecoveryOutcome.REFUSED, StagedApplyRecoveryOutcome.FAILED}
        if holds_an_error != (self.error is not None):
            raise ValueError(
                f"A report with the outcome {self.outcome.value} must {'hold' if holds_an_error else 'not hold'} an "
                "error"
            )


class StagedApplyRecoverer:
    """Rolls back the applies of staged schema changes whose worker stopped, and ends their records as failed.

    The schema change of each apply stays staged, so the schema owner can apply it again. Each step can run again, so a
    second run after one that stopped part way completes it; when the first run cleared the locks of the apply, the
    second run recovers it only with force.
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
            self._report(
                apply=apply,
                outcome=StagedApplyRecoveryOutcome.RECOVERABLE
                if refusal is None
                else StagedApplyRecoveryOutcome.REFUSED,
                error=refusal,
            )
            for apply, refusal in await self._find_stopped(branch_name=branch_name, force=force)
        ]

    async def recover(
        self, *, branch_name: str | None, application_ids: frozenset[str], force: bool
    ) -> list[StagedApplyRecoveryReport]:
        """Roll back each stopped apply of `application_ids` that is not refused, fail its records and clear its locks.

        Args:
            branch_name: The branch whose apply to recover; none for every branch.
            application_ids: The applications of the applies to recover, which a preview listed; any other stopped
                apply is left as it is.
            force: Whether to recover an apply that no worker holds the lock of, or whose migration is waiting or
                running, and to delete its apply lock and the global schema lock when their token names no worker.

        Returns:
            One report for each stopped apply of `application_ids`, with the error of a recovery that was refused or
            failed; an empty list when none of them is stopped.

        """
        reports: list[StagedApplyRecoveryReport] = []
        for apply, refusal in await self._find_stopped(branch_name=branch_name, force=force):
            if apply.application_id not in application_ids:
                continue
            if refusal is not None:
                reports.append(self._report(apply=apply, outcome=StagedApplyRecoveryOutcome.REFUSED, error=refusal))
                continue
            reports.append(await self._recover_one(apply=apply, force=force))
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

    async def _recover_one(self, *, apply: RunningStagedApply, force: bool) -> StagedApplyRecoveryReport:
        log.info(
            "schema_change.staged_apply.recovery.started",
            branch=apply.branch,
            schema_change_id=apply.schema_change_id,
            application_id=apply.application_id,
            at=apply.at.to_string(),
        )
        started_at = time.monotonic()
        step = StagedApplyRecoveryStep.BRANCH_READ
        try:
            branch = await self.branch_reader.get_branch(name=apply.branch)
            step = StagedApplyRecoveryStep.ROLLBACK
            await self.rollbacker.rollback(target_branch=branch, ats=[apply.at], scope=RollbackScope.AT_TIMESTAMP)
            step = StagedApplyRecoveryStep.REALIGNMENT
            await self.schema_realigner.realign(
                branch_name=apply.branch,
                captured_schema_changed_at=apply.branch_schema_changed_at.to_string()
                if apply.branch_schema_changed_at is not None
                else None,
            )
            step = StagedApplyRecoveryStep.LOCK_CLEARING
            await self._clear_locks(branch_name=apply.branch, force=force)
            # The application is ended last, because a run that stops before it finds the apply again.
            step = StagedApplyRecoveryStep.RECORDS_UPDATE
            marked = await self.repository.mark_stopped_apply_failed(
                application_id=apply.application_id,
                error=SCHEMA_CHANGE_STAGED_APPLY_STOPPED_ERROR,
                user_id=SYSTEM_USER_ID,
            )
        # Each apply is recovered on its own, and the rollback, the realignment and the writes raise many types; the
        # failure is reported for this apply and the others are still recovered.
        except Exception as exc:
            log.exception(
                "schema_change.staged_apply.recovery.failed",
                branch=apply.branch,
                application_id=apply.application_id,
                step=step.name,
            )
            template = (
                SCHEMA_CHANGE_STAGED_APPLY_RECOVERY_RECORDS_FAILED_ERROR
                if step is StagedApplyRecoveryStep.RECORDS_UPDATE
                else SCHEMA_CHANGE_STAGED_APPLY_RECOVERY_STEP_FAILED_ERROR
            )
            return self._report(
                apply=apply,
                outcome=StagedApplyRecoveryOutcome.FAILED,
                error=template.format(step=step.value, error=error_text(exc)),
            )

        if not marked:
            log.warning(
                "schema_change.staged_apply.recovery.already_ended",
                branch=apply.branch,
                application_id=apply.application_id,
            )
            return self._report(
                apply=apply,
                outcome=StagedApplyRecoveryOutcome.FAILED,
                error=SCHEMA_CHANGE_STAGED_APPLY_RECOVERY_ALREADY_ENDED_ERROR,
            )
        log.info(
            "schema_change.staged_apply.recovery.completed",
            branch=apply.branch,
            application_id=apply.application_id,
            duration_ms=int((time.monotonic() - started_at) * 1000),
        )
        return self._report(apply=apply, outcome=StagedApplyRecoveryOutcome.RECOVERED, error=None)

    async def _clear_locks(self, *, branch_name: str, force: bool) -> None:
        """Delete the locks that the apply of the branch holds until it ends, unless an active worker holds one.

        The apply lock and the global schema lock have no time to live, so with force they are also deleted when their
        token names no worker; the impact lock ends with its time to live.
        """
        impact_lock = get_lock_cache_key(name=branch_name, namespace=SCHEMA_CHANGE_STAGED_IMPACT_LOCK_NAMESPACE)
        locks_without_expiry = [
            get_lock_cache_key(name=branch_name, namespace=SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE),
            get_lock_cache_key(name=GLOBAL_SCHEMA_LOCK),
        ]
        await self.lock_cleaner.clear_if_holder_dead(keys=[impact_lock, *locks_without_expiry])
        if force:
            await self.lock_cleaner.clear_if_token_unreadable(keys=locks_without_expiry)

    def _report(
        self, *, apply: RunningStagedApply, outcome: StagedApplyRecoveryOutcome, error: str | None
    ) -> StagedApplyRecoveryReport:
        return StagedApplyRecoveryReport(
            branch=apply.branch,
            schema_change_id=apply.schema_change_id,
            application_id=apply.application_id,
            at=apply.at,
            outcome=outcome,
            error=error,
        )
