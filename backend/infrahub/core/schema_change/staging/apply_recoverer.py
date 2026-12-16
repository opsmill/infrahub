from __future__ import annotations

import time
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING

from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.branch.filters import BranchListFilters
from infrahub.core.constants import SYSTEM_USER_ID
from infrahub.core.query.rollback import RollbackScope
from infrahub.core.schema_change.application_runner import error_text
from infrahub.core.schema_change.constants import (
    SCHEMA_CHANGE_STAGED_APPLY_RECOVERY_ALREADY_ENDED_ERROR,
    SCHEMA_CHANGE_STAGED_APPLY_RECOVERY_ENDED_DURING_ROLLBACK_ERROR,
    SCHEMA_CHANGE_STAGED_APPLY_RECOVERY_LOCK_ABSENT_ERROR,
    SCHEMA_CHANGE_STAGED_APPLY_RECOVERY_MIGRATION_RUNNING_ERROR,
    SCHEMA_CHANGE_STAGED_APPLY_RECOVERY_STEP_FAILED_ERROR,
    SCHEMA_CHANGE_STAGED_APPLY_STOPPED_ERROR,
    SCHEMA_CHANGE_STAGED_IMPACT_LOCK_NAMESPACE,
)
from infrahub.core.schema_change.repository import StoppedApplyStepFailure
from infrahub.core.schema_change.staging.apply_lock_reader import StagedApplyLockStatus
from infrahub.database import retry_db_transaction
from infrahub.lock import GLOBAL_SCHEMA_LOCK, get_lock_cache_key
from infrahub.log import get_logger

if TYPE_CHECKING:
    from collections.abc import Collection

    from infrahub.core.merge.schema_realigner import DestinationSchemaRealigner
    from infrahub.core.rollback import GraphRollbacker
    from infrahub.core.schema_change.protocols import BranchStateReader, StagedApplyBranchStatusWriter
    from infrahub.core.schema_change.repository import RunningStagedApply, SchemaChangeRepository
    from infrahub.core.schema_change.staging.apply_lock_reader import StagedApplyLockReader
    from infrahub.core.timestamp import Timestamp
    from infrahub.database import InfrahubDatabase
    from infrahub.locks.cleaner import StaleLockCleaner
    from infrahub.services.protocols import WorkerLiveness

log = get_logger()


class StagedApplyRecoveryOutcome(Enum):
    RECOVERABLE = "recoverable"
    """A preview found the branch to recover, and a recovery would recover it."""

    RECOVERED = "recovered"
    REFUSED = "refused"
    """The apply stopped, but a worker may still write for it, so it is not recovered without force."""

    FAILED = "failed"


class StagedApplyRecoveryAction(Enum):
    """What the recovery of one branch does."""

    ROLLBACK = "rollback"
    """The writes of the branch are blocked by an apply whose application is running: roll back the writes of the
    apply, end its records as failed, clear its locks and reopen the branch."""

    REOPEN = "reopen"
    """The writes of the branch are blocked by an apply that has no running application: clear its locks and reopen
    the branch."""

    LOCK_CLEARING = "lock_clearing"
    """The writes of the branch are not blocked, and a worker that stopped holds its apply lock: clear the locks."""


class StagedApplyRecoveryStep(Enum):
    """The steps of the recovery of one branch, in their order; each value names the step in the error of a failure."""

    BRANCH_READ = "read of the branch"
    BRANCH_FAILURE = "change of the branch to the status apply failed"
    STEP_FAILURE = "change of the step of the apply to failed"
    ROLLBACK = "rollback of the writes of the apply"
    REALIGNMENT = "restore of the schema hash of the branch"
    RECORDS_UPDATE = "update of the records of the apply"
    LOCK_CLEARING = "clearing of the locks of the apply"
    BRANCH_REOPENING = "reopening of the branch"


@dataclass(frozen=True)
class StagedApplyRecoveryReport:
    """What a preview or a recovery found or did for one branch."""

    branch: str
    action: StagedApplyRecoveryAction
    schema_change_id: str | None
    application_id: str | None
    """The running application of the apply; none when the action is not a rollback."""

    at: Timestamp | None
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
        holds_an_application = self.action is StagedApplyRecoveryAction.ROLLBACK
        if holds_an_application != (self.application_id is not None):
            raise ValueError(
                f"A report with the action {self.action.value} must "
                f"{'hold' if holds_an_application else 'not hold'} an application"
            )


@dataclass(frozen=True)
class _RecoveryCandidate:
    branch: str
    action: StagedApplyRecoveryAction
    apply: RunningStagedApply | None
    refusal: str | None


class StagedApplyRecoverer:
    """Recovers the branches whose apply of a staged schema change failed without a complete rollback, or whose worker stopped.

    A branch whose apply failed or stopped stays in the status applying or apply failed, with its writes blocked. The
    recovery sets the step of the apply to failed, so a migration that has not started writes nothing, rolls back the
    writes of the apply that the records tell, ends the records as failed, clears the locks of the apply, then gives
    the branch the status open and lifts the block. The schema change stays staged, so the schema owner can apply it
    again. The recovery sets an applying branch to apply failed before its first write, so a run that
    stops part way leaves a branch that the next run recovers without force. A forced recovery also sets a running
    migration record to failed, so a run that stops after that is not refused by the record. It runs outside a
    transaction, so its rollback and its restore of the schema hash run again after a transient database error.
    """

    def __init__(
        self,
        *,
        db: InfrahubDatabase,
        repository: SchemaChangeRepository,
        branch_reader: BranchStateReader,
        branch_status: StagedApplyBranchStatusWriter,
        lock_reader: StagedApplyLockReader,
        rollbacker: GraphRollbacker,
        schema_realigner: DestinationSchemaRealigner,
        lock_cleaner: StaleLockCleaner,
        worker_liveness: WorkerLiveness,
    ) -> None:
        self.db = db
        self.repository = repository
        self.branch_reader = branch_reader
        self.branch_status = branch_status
        self.lock_reader = lock_reader
        self.rollbacker = rollbacker
        self.schema_realigner = schema_realigner
        self.lock_cleaner = lock_cleaner
        self.worker_liveness = worker_liveness

    async def preview(self, *, branch_name: str | None, force: bool) -> list[StagedApplyRecoveryReport]:
        """Return one report for each branch that a recovery would recover or refuse, and write nothing.

        Args:
            branch_name: The branch to recover; none for every branch.
            force: Whether to recover a branch that is still applying while no worker holds the lock of its apply, and
                an apply with a running migration record.

        """
        return [
            self._report(
                candidate=candidate,
                outcome=StagedApplyRecoveryOutcome.RECOVERABLE
                if candidate.refusal is None
                else StagedApplyRecoveryOutcome.REFUSED,
                error=candidate.refusal,
            )
            for candidate in await self._find(branch_name=branch_name, force=force)
        ]

    async def recover(
        self, *, branch_name: str | None, branch_names: frozenset[str], force: bool
    ) -> list[StagedApplyRecoveryReport]:
        """Recover each branch of `branch_names` whose recovery is not refused.

        Args:
            branch_name: The branch to recover; none for every branch.
            branch_names: The branches to recover, which a preview listed; any other branch is left as it is.
            force: Whether to recover a branch that is still applying while no worker holds the lock of its apply, to
                recover an apply with a running migration record and set that record to failed, and to delete the apply
                lock and the global schema lock when their token names no worker.

        Returns:
            One report for each branch of `branch_names` that still needs a recovery, with the error of a recovery that
            was refused or failed; an empty list when none of them needs one.

        """
        candidates = [
            candidate
            for candidate in await self._find(branch_name=branch_name, force=force)
            if candidate.branch in branch_names
        ]
        if all(candidate.refusal is not None for candidate in candidates):
            active_worker_ids: set[str] = set()
        else:
            active_worker_ids = await self.worker_liveness.list_active_worker_ids()
        return [
            self._report(candidate=candidate, outcome=StagedApplyRecoveryOutcome.REFUSED, error=candidate.refusal)
            if candidate.refusal is not None
            else await self._recover_one(candidate=candidate, force=force, active_worker_ids=active_worker_ids)
            for candidate in candidates
        ]

    async def _find(self, *, branch_name: str | None, force: bool) -> list[_RecoveryCandidate]:
        """Return each branch that needs a recovery, with the refusal of its recovery, or none when it can be recovered.

        A branch in apply failed needs one. A branch still applying needs one when a worker that is not active holds the
        lock of its apply past the grace period, and is refused without force when no worker holds that lock. A branch
        that is neither needs its locks cleared when a worker that is not active holds its apply lock past the grace
        period. A recovery that would roll back an apply with a migration recorded as running is refused without
        force, because a worker may still write for it; a worker that stopped during a migration leaves its record
        running, so only force recovers that apply. A migration that waits for a task worker refuses nothing, because
        the recovery fails the step of the apply before it rolls back.
        """
        blocked = await Branch.get_list(
            db=self.db,
            branch_filters=BranchListFilters(
                name=branch_name, statuses=[BranchStatus.APPLYING, BranchStatus.APPLY_FAILED]
            ),
        )
        blocked = [branch for branch in blocked if branch_name is None or branch.name == branch_name]
        blocked_names = {branch.name for branch in blocked}
        locked_branches = [
            locked_branch
            for locked_branch in await self._list_branches_with_an_apply_lock(branch_name=branch_name)
            if locked_branch not in blocked_names
        ]
        locks = await self.lock_reader.read_each(branches=sorted(blocked_names | set(locked_branches)))

        candidates: list[_RecoveryCandidate] = []
        for branch in sorted(blocked, key=lambda branch: branch.name):
            refusal: str | None = None
            if branch.status == BranchStatus.APPLYING:
                lock_status = locks[branch.name].status
                if lock_status is StagedApplyLockStatus.HELD:
                    continue
                if lock_status is StagedApplyLockStatus.ABSENT and not force:
                    refusal = SCHEMA_CHANGE_STAGED_APPLY_RECOVERY_LOCK_ABSENT_ERROR
            applies = await self.repository.list_running_staged_applies(branch=branch.name)
            apply = applies[0] if applies else None
            if apply is not None and apply.has_running_migration and not force:
                refusal = SCHEMA_CHANGE_STAGED_APPLY_RECOVERY_MIGRATION_RUNNING_ERROR
            candidates.append(
                _RecoveryCandidate(
                    branch=branch.name,
                    action=StagedApplyRecoveryAction.ROLLBACK
                    if apply is not None
                    else StagedApplyRecoveryAction.REOPEN,
                    apply=apply,
                    refusal=refusal,
                )
            )

        candidates.extend(
            _RecoveryCandidate(
                branch=locked_branch, action=StagedApplyRecoveryAction.LOCK_CLEARING, apply=None, refusal=None
            )
            for locked_branch in locked_branches
            if locks[locked_branch].status is StagedApplyLockStatus.LEFT
        )
        return candidates

    async def _list_branches_with_an_apply_lock(self, *, branch_name: str | None) -> list[str]:
        if branch_name is not None:
            return [branch_name]
        return await self.lock_reader.list_locked_branches()

    async def _recover_one(
        self, *, candidate: _RecoveryCandidate, force: bool, active_worker_ids: Collection[str]
    ) -> StagedApplyRecoveryReport:
        apply = candidate.apply
        log.info(
            "schema_change.staged_apply.recovery.started",
            branch=candidate.branch,
            action=candidate.action.value,
            application_id=apply.application_id if apply is not None else None,
            at=apply.at.to_string() if apply is not None else None,
        )
        started_at = time.monotonic()
        step = StagedApplyRecoveryStep.BRANCH_READ
        try:
            if candidate.action is StagedApplyRecoveryAction.LOCK_CLEARING:
                step = StagedApplyRecoveryStep.LOCK_CLEARING
                await self._clear_locks(branch_name=candidate.branch, force=False, active_worker_ids=active_worker_ids)
            else:
                branch = await self.branch_reader.get_branch(name=candidate.branch)
                if branch.status == BranchStatus.APPLYING:
                    step = StagedApplyRecoveryStep.BRANCH_FAILURE
                    await self.branch_status.mark_apply_failed(branch=branch)
                if apply is not None:
                    step = StagedApplyRecoveryStep.STEP_FAILURE
                    step_failure = await self.repository.fail_stopped_apply_step(
                        application_id=apply.application_id,
                        error=SCHEMA_CHANGE_STAGED_APPLY_STOPPED_ERROR,
                        fail_running_migrations=force,
                    )
                    if step_failure is not StoppedApplyStepFailure.FAILED:
                        log.warning(
                            "schema_change.staged_apply.recovery.refused",
                            branch=apply.branch,
                            application_id=apply.application_id,
                            reason=step_failure.value,
                        )
                        return self._report(
                            candidate=candidate,
                            outcome=StagedApplyRecoveryOutcome.REFUSED,
                            error=SCHEMA_CHANGE_STAGED_APPLY_RECOVERY_MIGRATION_RUNNING_ERROR
                            if step_failure is StoppedApplyStepFailure.MIGRATION_RUNNING
                            else SCHEMA_CHANGE_STAGED_APPLY_RECOVERY_ALREADY_ENDED_ERROR,
                        )
                    step = StagedApplyRecoveryStep.ROLLBACK
                    await self._roll_back(branch=branch, apply=apply)
                    step = StagedApplyRecoveryStep.REALIGNMENT
                    await self._restore_schema_hash(apply=apply)
                    step = StagedApplyRecoveryStep.RECORDS_UPDATE
                    marked = await self.repository.mark_staged_failed(
                        application_id=apply.application_id,
                        error=SCHEMA_CHANGE_STAGED_APPLY_STOPPED_ERROR,
                        user_id=SYSTEM_USER_ID,
                    )
                    if not marked:
                        log.warning(
                            "schema_change.staged_apply.recovery.ended_during_rollback",
                            branch=apply.branch,
                            application_id=apply.application_id,
                        )
                        return self._report(
                            candidate=candidate,
                            outcome=StagedApplyRecoveryOutcome.FAILED,
                            error=SCHEMA_CHANGE_STAGED_APPLY_RECOVERY_ENDED_DURING_ROLLBACK_ERROR,
                        )
                # The locks are cleared while the writes of the branch are still blocked.
                step = StagedApplyRecoveryStep.LOCK_CLEARING
                await self._clear_locks(branch_name=candidate.branch, force=force, active_worker_ids=active_worker_ids)
                step = StagedApplyRecoveryStep.BRANCH_REOPENING
                # The realignment saved the branch, so the branch is read again before its status is saved.
                await self.branch_status.reopen(
                    branch=await self.branch_reader.get_branch(name=candidate.branch), status=BranchStatus.OPEN
                )
        # Each branch is recovered on its own, and the rollback, the realignment and the writes raise many types; the
        # failure is reported for this branch and the others are still recovered.
        except Exception as exc:
            log.exception(
                "schema_change.staged_apply.recovery.failed",
                branch=candidate.branch,
                application_id=apply.application_id if apply is not None else None,
                step=step.name,
            )
            return self._report(
                candidate=candidate,
                outcome=StagedApplyRecoveryOutcome.FAILED,
                error=SCHEMA_CHANGE_STAGED_APPLY_RECOVERY_STEP_FAILED_ERROR.format(
                    step=step.value, error=error_text(exc)
                ),
            )

        log.info(
            "schema_change.staged_apply.recovery.completed",
            branch=candidate.branch,
            action=candidate.action.value,
            duration_ms=int((time.monotonic() - started_at) * 1000),
        )
        return self._report(candidate=candidate, outcome=StagedApplyRecoveryOutcome.RECOVERED, error=None)

    @retry_db_transaction(name="staged_apply_recovery_rollback")
    async def _roll_back(self, *, branch: Branch, apply: RunningStagedApply) -> None:
        """Roll back the writes of the apply; the rollback is resumable, so a rollback stopped by a transient error runs again."""
        await self.rollbacker.rollback(target_branch=branch, ats=[apply.at], scope=RollbackScope.AT_TIMESTAMP)

    @retry_db_transaction(name="staged_apply_recovery_realignment")
    async def _restore_schema_hash(self, *, apply: RunningStagedApply) -> None:
        """Restore the schema hash of the branch; it reads the branch again, so one stopped by a transient error runs again."""
        await self.schema_realigner.realign(
            branch_name=apply.branch,
            captured_schema_changed_at=apply.branch_schema_changed_at.to_string()
            if apply.branch_schema_changed_at is not None
            else None,
        )

    async def _clear_locks(self, *, branch_name: str, force: bool, active_worker_ids: Collection[str]) -> None:
        """Delete the locks that the apply of the branch holds until it ends, unless a worker of `active_worker_ids` holds one.

        The apply lock and the global schema lock have no time to live, so with force they are also deleted when their
        token names no worker; the impact lock ends with its time to live.
        """
        impact_lock = get_lock_cache_key(name=branch_name, namespace=SCHEMA_CHANGE_STAGED_IMPACT_LOCK_NAMESPACE)
        locks_without_expiry = [
            self.lock_reader.cache_key(branch=branch_name),
            get_lock_cache_key(name=GLOBAL_SCHEMA_LOCK),
        ]
        await self.lock_cleaner.clear_if_holder_inactive(
            keys=[impact_lock, *locks_without_expiry], active_worker_ids=active_worker_ids
        )
        if force:
            await self.lock_cleaner.clear_if_token_unreadable(keys=locks_without_expiry)

    def _report(
        self, *, candidate: _RecoveryCandidate, outcome: StagedApplyRecoveryOutcome, error: str | None
    ) -> StagedApplyRecoveryReport:
        apply = candidate.apply
        return StagedApplyRecoveryReport(
            branch=candidate.branch,
            action=candidate.action,
            schema_change_id=apply.schema_change_id if apply is not None else None,
            application_id=apply.application_id if apply is not None else None,
            at=apply.at if apply is not None else None,
            outcome=outcome,
            error=error,
        )
