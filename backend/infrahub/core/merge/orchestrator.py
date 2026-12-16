from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from opentelemetry import trace

from infrahub import config, lock
from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.diff.model.path import BranchTrackingId
from infrahub.core.registry import registry
from infrahub.core.schema_change.enums import SchemaChangeApplicationStatus
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import (
    MergeConflictsUnresolvedError,
    MergeConstraintsViolatedError,
    MergeFailedError,
    MergeFinalCheckFailedError,
    MergeRecoveryRequiredError,
    MergeRefusedError,
    MergeSchemaChangesRefusedError,
    MergeSchemaStepFailedError,
)
from infrahub.log import get_logger

from .application_closer import FailedMergeApplication
from .rollback_handler import PreMergeState
from .write_blocker import MergeProtectionState

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.branch.status_checker import BranchStatusChecker
    from infrahub.context import InfrahubContext
    from infrahub.core.changelog.models import NodeChangelog
    from infrahub.core.constants import DiffAction
    from infrahub.core.diff.ipam_diff_parser import IpamDiffParser
    from infrahub.core.diff.model.path import EnrichedDiffRoot
    from infrahub.core.diff.repository.repository import DiffRepository
    from infrahub.core.diff.summary_cache import DiffSummaryCache
    from infrahub.core.diff.summary_serializer import DiffSummarySerializer
    from infrahub.core.ipam.model import IpamNodeDetails
    from infrahub.core.models import SchemaDiff
    from infrahub.core.schema.manager import SchemaManager
    from infrahub.core.schema_change.merge_application_repository import MergeApplicationRecord
    from infrahub.core.schema_change.protocols import MergeApplicationStore
    from infrahub.core.schema_change.staging.guard import StagedSchemaChangeGuard
    from infrahub.database import InfrahubDatabase
    from infrahub.log import InfrahubLogger

    from .graph_merger import GraphMerger
    from .post_merge import PostMergeDispatcher
    from .rollback_handler import MergeRollbackHandler
    from .schema_gate import MergeSchemaGateResult
    from .schema_step_applier import MergeSchemaStepApplier
    from .start_gate import MergeStartGate
    from .write_blocker import MergeProtection, MergeWriteBlocker


def refuse_merge_under_protection(protection: MergeProtection | None, source_branch: str) -> None:
    """Refuse a merge while the merge of another branch holds the write protection.

    Raises:
        MergeRefusedError: When the merge of another branch is in progress.
        MergeRecoveryRequiredError: When the merge of another branch failed and an administrator must recover it.

    """
    if protection is None or protection.branch == source_branch:
        return
    if protection.state == MergeProtectionState.MERGE_FAILED:
        raise MergeRecoveryRequiredError(
            identifier=source_branch,
            message=(
                f"Cannot merge, because the merge of branch {protection.branch} failed and left the default branch "
                "protected. An administrator must run `infrahub recover merge` before another merge."
            ),
            merging_branch=protection.branch,
        )
    raise MergeRefusedError("Cannot merge a branch while a merge is in progress.")


@dataclass(frozen=True)
class _GraphMergeResult:
    """What the merge under the global graph lock gives the work that follows it."""

    branch_diff: EnrichedDiffRoot
    ipam_node_details: list[IpamNodeDetails]
    schema_diff: SchemaDiff | None
    """What the steps changed in the schema of the destination, or none when they changed nothing."""

    schema_hash: str | None
    """The schema hash of the destination after the steps, or none when they changed nothing."""


REFUSED_AFTER_SCHEMA_CHECKS_ERROR = (
    "The merge was refused before its first write, after the checks of its schema changes passed."
)
MERGE_REFUSAL_ERRORS = (MergeRefusedError, MergeConflictsUnresolvedError, MergeConstraintsViolatedError)
ROLLED_BACK_ADVICE = "The merge was rolled back and the default branch is unchanged. Fix the cause and merge again."
NOT_ROLLED_BACK_ADVICE = (
    "The merge could not be rolled back. An administrator runs `infrahub recover merge`, or "
    "`infrahub recover merge --force` when it finds nothing to recover."
)


def build_merge_failed_error(*, branch_name: str, error: BaseException, rolled_back: bool) -> MergeFailedError:
    """Build the error of a merge that failed after its first write, with a reason only for a failed graph merge, step or final check.

    The text of any other error is left out, because it can hold a value of a node or a message of the database. The
    text ends with what the user does next, which depends on whether the rollback succeeded.
    """
    reason: str | None = None
    if isinstance(error, MergeSchemaStepFailedError | MergeFinalCheckFailedError):
        reason = error.message
    elif isinstance(error, MergeFailedError):
        reason = error.reason
    return MergeFailedError(
        branch_name=branch_name,
        reason=reason,
        advice=ROLLED_BACK_ADVICE if rolled_back else NOT_ROLLED_BACK_ADVICE,
    )


class ChangelogCollector(Protocol):
    """Turns a branch diff into the per-node changelogs the merge event carries."""

    async def collect_changelogs(self) -> Sequence[tuple[DiffAction, NodeChangelog]]: ...


class ChangelogCollectorFactory(Protocol):
    """Builds a changelog collector for a diff, reading the graph through the given database and branch."""

    def __call__(self, *, diff: EnrichedDiffRoot, db: InfrahubDatabase, branch: Branch) -> ChangelogCollector: ...


def build_failed_merge_application(
    *, application: MergeApplicationRecord, error: BaseException, branch_name: str, refused_before_first_write: bool
) -> FailedMergeApplication:
    """Return the application of a failed merge with the status and the errors that close it after the rollback.

    A refusal of the schema changes keeps its own text, which holds no value of a node; any other refusal before the
    first write gets a fixed text.
    """
    if refused_before_first_write:
        refusal_text = (
            error.message if isinstance(error, MergeSchemaChangesRefusedError) else REFUSED_AFTER_SCHEMA_CHECKS_ERROR
        )
        return FailedMergeApplication(
            record=application,
            reverted_status=SchemaChangeApplicationStatus.REFUSED,
            reverted_error=refusal_text,
            failed_error=refusal_text,
        )
    return FailedMergeApplication(
        record=application,
        reverted_status=SchemaChangeApplicationStatus.ROLLED_BACK,
        reverted_error=build_merge_failed_error(branch_name=branch_name, error=error, rolled_back=True).message,
        failed_error=build_merge_failed_error(branch_name=branch_name, error=error, rolled_back=False).message,
    )


class BranchMergeOrchestrator:
    """Drive a branch merge: pre-checks, graph merge, steps of the schema changes, status transitions, follow-ups."""

    def __init__(
        self,
        db: InfrahubDatabase,
        source_branch: Branch,
        destination_branch: Branch,
        graph_merger: GraphMerger,
        schema_step_applier: MergeSchemaStepApplier,
        merge_applications: MergeApplicationStore,
        schema_manager: SchemaManager,
        rollback_handler: MergeRollbackHandler,
        post_merge_dispatcher: PostMergeDispatcher,
        merge_write_blocker: MergeWriteBlocker,
        merge_start_gate: MergeStartGate,
        staged_change_guard: StagedSchemaChangeGuard,
        branch_status_checker: BranchStatusChecker,
        ipam_diff_parser: IpamDiffParser,
        diff_repository: DiffRepository,
        diff_serializer: DiffSummarySerializer,
        diff_summary_cache: DiffSummaryCache,
        changelog_collector_factory: ChangelogCollectorFactory,
        logger: InfrahubLogger | None = None,
    ) -> None:
        self.db = db
        self.source_branch = source_branch
        self.destination_branch = destination_branch
        self.graph_merger = graph_merger
        self.schema_step_applier = schema_step_applier
        self.merge_applications = merge_applications
        self.schema_manager = schema_manager
        self.rollback_handler = rollback_handler
        self.post_merge_dispatcher = post_merge_dispatcher
        self.merge_write_blocker = merge_write_blocker
        self.merge_start_gate = merge_start_gate
        self.staged_change_guard = staged_change_guard
        self.branch_status_checker = branch_status_checker
        self.ipam_diff_parser = ipam_diff_parser
        self.diff_repository = diff_repository
        self.diff_serializer = diff_serializer
        self.diff_summary_cache = diff_summary_cache
        self.changelog_collector_factory = changelog_collector_factory
        self.log = logger or get_logger()

    async def merge(self, *, context: InfrahubContext, proposed_change_id: str | None = None) -> None:
        """Merge the source branch into the destination branch, and roll the merge back when it fails.

        A refusal before the first write to the destination branch is raised as it is.

        Raises:
            StagedSchemaChangeRefusedError: When a schema change is staged on the source branch once the merge holds the
                global graph lock; nothing was written.
            StagedApplyInProgressError: When the source or the destination branch is stored as applying once the merge
                holds the global graph lock; nothing was written.
            StagedApplyRecoveryRequiredError: When the source or the destination branch is stored as waiting for the
                recovery of its apply once the merge holds the global graph lock; nothing was written.
            MergeFailedError: When the merge fails after its first write, once the rollback has run; the error that
                caused the failure is its cause.

        """
        user_id = context.account.account_id

        refuse_merge_under_protection(
            protection=await self.merge_write_blocker.get(), source_branch=self.source_branch.name
        )

        # Publish the shared write-protection key before any graph write
        await self.merge_start_gate.block_writes(branch=self.source_branch)

        self.log.info("Acquiring global graph lock for merge")
        graph_lock = lock.registry.global_graph_lock()
        try:
            await graph_lock.acquire()
        except BaseException:
            # Nothing was written, so only the write protection is lifted.
            await self.merge_write_blocker.delete()
            raise
        try:
            self.log.info("Global graph lock acquired for merge")
            merged = await self._merge_under_graph_lock(
                context=context, user_id=user_id, proposed_change_id=proposed_change_id
            )
        finally:
            await graph_lock.release()

        # Failing to update diffs must not fail the merge or trigger a rollback of correct data.
        try:
            await self.diff_repository.mark_tracking_ids_merged(
                tracking_ids=[BranchTrackingId(name=self.source_branch.name)]
            )
            await self.diff_repository.freeze_diffs_for_branch(branch_name=self.source_branch.name)
        except Exception:
            self.log.exception("Diff finalization failed after merge; merge is committed, continuing")

        # Point of no return: merge fully succeeded. Advance to MERGED.
        self.source_branch.status = BranchStatus.MERGED
        await self.source_branch.save(db=self.db, user_id=user_id)
        self._cache_source_branch()

        # Lift the write protection now that the merge has fully succeeded.
        await self.merge_write_blocker.delete()

        await self._run_post_merge(
            context=context,
            proposed_change_id=proposed_change_id,
            ipam_node_details=merged.ipam_node_details,
            branch_diff=merged.branch_diff,
            schema_diff=merged.schema_diff,
            schema_hash=merged.schema_hash,
        )

    async def _merge_under_graph_lock(
        self, *, context: InfrahubContext, user_id: str, proposed_change_id: str | None
    ) -> _GraphMergeResult:
        """Merge the graph and apply the schema steps, and roll the merge back when it fails, while the caller holds the global graph lock.

        The steps save the schema of the destination one at a time, so a schema load or a rebase that ran between two
        of them, or between a failure and its rollback, would read a schema that the rollback then removes.

        Raises:
            StagedSchemaChangeRefusedError: When a schema change is staged on the source branch; nothing was written.
            StagedApplyInProgressError: When the source or the destination branch is stored as applying; nothing was
                written.
            StagedApplyRecoveryRequiredError: When the source or the destination branch is stored as waiting for the
                recovery of its apply; nothing was written.
            MergeFailedError: When the merge fails after its first write, once the rollback has run.

        """
        schema_diff: SchemaDiff | None = None
        schema_updated_hash: str | None = None
        gate_result: MergeSchemaGateResult | None = None
        pre_merge_state: PreMergeState | None = None

        try:
            # A staging holds the schema lock from its check of the write block to its write, so under the graph lock
            # every staging either wrote already or is refused.
            await self.staged_change_guard.refuse_merge(
                branch=self.source_branch.name, proposed_change_id=proposed_change_id
            )
            # An apply holds the schema lock while it runs, so under the graph lock the stored status shows how an apply
            # that ran while the merge waited ended.
            await self.branch_status_checker.check_stored_applying_status(branch_name=self.source_branch.name)
            await self.branch_status_checker.check_stored_applying_status(branch_name=self.destination_branch.name)
            # Taken under the graph lock, which includes the schema lock, so that a schema load in flight commits
            # before this capture and the merge start.
            pre_merge_state = await self._capture_pre_merge_state()
            merge_at = pre_merge_state.captured_at
            await self._record_merge_start(merge_at=merge_at, user_id=user_id)
            with trace.get_tracer(__name__).start_as_current_span("merge.graph_merge"):
                gate_result = await self.graph_merger.merge(at=merge_at, user_id=user_id)

            self.log.info("Loading enriched diff")
            with trace.get_tracer(__name__).start_as_current_span("merge.load_diff"):
                branch_diff = await self.diff_repository.get_one(
                    diff_branch_name=self.source_branch.name,
                    tracking_id=BranchTrackingId(name=self.source_branch.name),
                )

            with trace.get_tracer(__name__).start_as_current_span("merge.schema_steps"):
                applied_schema_diff = await self.schema_step_applier.apply(
                    gate_result=gate_result, merge_at=merge_at, context=context, user_id=user_id
                )
            if applied_schema_diff is not None and applied_schema_diff.all:
                # Scope for the post-merge derived-value refresh: what the merge changed on the destination.
                schema_diff = applied_schema_diff
                schema_updated_hash = self.schema_manager.get_schema_branch(
                    name=self.destination_branch.name
                ).get_hash()

            # Compute the IPAM reconciliation details while the diff is still live. Submission is
            # deferred until after the MERGED transition because recovery cannot completely roll back
            # the changes made during reconciliation.
            with trace.get_tracer(__name__).start_as_current_span("merge.ipam_details"):
                ipam_node_details = await self.ipam_diff_parser.get_changed_ipam_node_details(
                    source_branch_name=self.source_branch.name,
                    target_branch_name=self.destination_branch.name,
                )
        except BaseException as exc:
            if pre_merge_state is None:
                # Nothing was written before the capture, so only the write protection is lifted.
                await self.merge_write_blocker.delete()
                raise
            merge_failed_error = await self._roll_back(
                error=exc,
                graph_merged=gate_result is not None,
                steps_may_have_started=gate_result is not None and gate_result.application_id is not None,
                pre_merge_state=pre_merge_state,
                user_id=user_id,
            )
            if merge_failed_error is not None:
                raise merge_failed_error from exc
            raise

        return _GraphMergeResult(
            branch_diff=branch_diff,
            ipam_node_details=ipam_node_details,
            schema_diff=schema_diff,
            schema_hash=schema_updated_hash,
        )

    async def _roll_back(
        self,
        *,
        error: BaseException,
        graph_merged: bool,
        steps_may_have_started: bool,
        pre_merge_state: PreMergeState,
        user_id: str,
    ) -> MergeFailedError | None:
        """Roll the merge back, and return the error to raise in place of `error`, or none to raise `error` as it is.

        Kept as it is: an error raised before the graph merge ended, other than the failure of the graph merge itself,
        and a cancellation. Any other error is replaced by an error whose advice depends on the rollback.

        The rollback covers the timestamp of each step that started. When the stored application of the merge cannot
        be read after a step may have started, those timestamps are not known, so the merge is not rolled back. When no
        step can have started, the merge is rolled back without the application, which stays open until the next merge
        of the branch deletes it. A merge that is not rolled back is left failed for a recovery.
        """
        failure_after_first_write = (
            error if isinstance(error, Exception) and (graph_merged or isinstance(error, MergeFailedError)) else None
        )
        if graph_merged and failure_after_first_write is not None:
            # The error that the user reads leaves this text out, so the log is the only place that keeps it.
            self.log.error("Merge failed after the graph merge, beginning rollback", exc_info=failure_after_first_write)
        else:
            self.log.error("Merge failed, beginning rollback", extra={"error": str(error)})

        try:
            application = await self.merge_applications.get_merge_application(
                source_branch=self.source_branch.name, merge_at=pre_merge_state.captured_at
            )
        # The read runs while the failure of the merge is handled, and must not replace it with an error of the database.
        except Exception:
            if steps_may_have_started:
                self.log.exception("Could not read the application of the merge; the merge is left for a recovery")
                await self._leave_for_recovery(user_id=user_id)
                return self._merge_failed_error(failure=failure_after_first_write, rolled_back=False)
            self.log.exception(
                "Could not read the application of the merge; no step started, so the merge is rolled back"
            )
            application = None

        rolled_back = await self.rollback_handler.rollback(
            step_timestamps=self._started_step_timestamps(error=error, application=application),
            pre_merge_state=pre_merge_state,
            application=None
            if application is None
            else build_failed_merge_application(
                application=application,
                error=error,
                branch_name=self.source_branch.name,
                refused_before_first_write=not graph_merged and isinstance(error, MERGE_REFUSAL_ERRORS),
            ),
            user_id=user_id,
        )
        if not rolled_back:
            await self._leave_for_recovery(user_id=user_id)
        return self._merge_failed_error(failure=failure_after_first_write, rolled_back=rolled_back)

    def _merge_failed_error(self, *, failure: Exception | None, rolled_back: bool) -> MergeFailedError | None:
        if failure is None:
            return None
        return build_merge_failed_error(branch_name=self.source_branch.name, error=failure, rolled_back=rolled_back)

    def _started_step_timestamps(
        self, *, error: BaseException, application: MergeApplicationRecord | None
    ) -> Sequence[Timestamp]:
        """Return the timestamp of each step that started, from the error when it holds them, else from the stored steps."""
        if isinstance(error, MergeSchemaStepFailedError | MergeFinalCheckFailedError):
            return error.step_timestamps
        if application is None:
            return ()
        return application.step_timestamps

    async def _leave_for_recovery(self, user_id: str) -> None:
        """Set the branch to MERGE_FAILED and the write protection to match, so that a recovery finds the merge; raises nothing but cancellation.

        A recovery finds a branch that is still merging only while a stopped worker holds the merge lock, and this merge
        releases the lock when it ends.
        """
        try:
            self.source_branch.status = BranchStatus.MERGE_FAILED
            await self.source_branch.save(db=self.db, user_id=user_id)
            self._cache_source_branch()
            await self.merge_write_blocker.set(branch=self.source_branch.name, state=MergeProtectionState.MERGE_FAILED)
        # The branch is set while the failure of the merge is handled, and must not replace it with an error of the database.
        except Exception:
            self.log.exception("Could not set the branch of the merge that was not rolled back to MERGE_FAILED")

    async def _run_post_merge(
        self,
        *,
        context: InfrahubContext,
        proposed_change_id: str | None,
        ipam_node_details: list[IpamNodeDetails],
        branch_diff: EnrichedDiffRoot,
        schema_diff: SchemaDiff | None,
        schema_hash: str | None,
    ) -> None:
        """Run the follow-ups and dispatch the events of a merge that is committed and unprotected."""
        # Persisted only past the point of no return, so a rolled-back merge leaves no entry behind.
        merge_diff_cache_key = await self._cache_diff_summary(branch_diff=branch_diff)

        # Collect changelogs only after write protection is lifted.
        node_events = await self._collect_node_events(branch_diff=branch_diff)

        await self.post_merge_dispatcher.run_follow_ups(
            branch=self.source_branch,
            context=context,
            proposed_change_id=proposed_change_id,
            ipam_node_details=ipam_node_details,
            merge_diff_cache_key=merge_diff_cache_key,
        )

        await self.post_merge_dispatcher.dispatch_events(
            branch=self.source_branch,
            proposed_change_id=proposed_change_id,
            node_events=node_events,
            context=context,
            schema_diff=schema_diff,
            schema_hash=schema_hash,
        )

    async def _collect_node_events(self, branch_diff: EnrichedDiffRoot) -> Sequence[tuple[DiffAction, NodeChangelog]]:
        """Collect the node changelogs from the merged branch's enriched diff."""
        # The merged branch sees the destination only as of its branch point, so changelogs are read on the destination.
        changelog_collector = self.changelog_collector_factory(
            diff=branch_diff, db=self.db, branch=self.destination_branch
        )
        with trace.get_tracer(__name__).start_as_current_span("merge.collect_changelogs") as span:
            node_events = await changelog_collector.collect_changelogs()
            span.set_attribute("changelog.changelog_count", len(node_events))
        return node_events

    async def _capture_pre_merge_state(self) -> PreMergeState:
        """Capture the state a rollback restores, with the destination as the database holds it, then the merge start.

        The destination branch is read from the database. When it has a hash and the cached branch has none or another
        one, the destination schema is loaded in full from the database and set in the registry.
        """
        db_branch = await Branch.get_by_name(db=self.db, name=self.destination_branch.name)
        db_hash = db_branch.schema_hash
        cached_hash = self.destination_branch.schema_hash
        if db_hash is None or (cached_hash is not None and db_hash.main == cached_hash.main):
            return PreMergeState(
                captured_at=Timestamp(),
                destination_schema_changed_at=self.destination_branch.schema_changed_at,
                source_branched_from=self.source_branch.branched_from,
            )

        self.log.info("Destination schema changed since this worker cached it, loading it from the database")
        db_schema = await self.schema_manager.load_schema_from_db(db=self.db, branch=db_branch)
        async with lock.registry.local_schema_lock():
            self.schema_manager.set_schema_branch(name=db_branch.name, schema=db_schema)
            # The merge collaborators share this branch object.
            self.destination_branch.schema_hash = db_hash
            self.destination_branch.schema_changed_at = db_branch.schema_changed_at

        return PreMergeState(
            captured_at=Timestamp(),
            destination_schema_changed_at=db_branch.schema_changed_at,
            source_branched_from=self.source_branch.branched_from,
        )

    async def _record_merge_start(self, *, merge_at: Timestamp, user_id: str) -> None:
        """Persist the merge-start markers a recovery depends on.

        ``merge_started_at`` gives an out-of-process recovery the point to roll the graph back from, and
        the destination's pre-merge ``schema_changed_at`` is captured alongside so recovery can restore
        it after the rollback.
        """
        self.source_branch.status = BranchStatus.MERGING
        self.source_branch.merge_started_at = merge_at.to_string()
        self.source_branch.pre_merge_destination_schema_changed_at = self.destination_branch.schema_changed_at
        await self.source_branch.save(db=self.db, user_id=user_id)
        self._cache_source_branch()

    def _cache_source_branch(self) -> None:
        """Cache a copy of the source branch as just saved, since the merge goes on changing its own object."""
        registry.refresh_cached_branch(self.source_branch.model_copy(deep=True))

    async def _cache_diff_summary(self, branch_diff: EnrichedDiffRoot) -> str | None:
        """Serialize the merge diff and persist its summary to the cache, returning the cache key.

        Returns None when selective execution is disabled, or when serialization or the cache write
        fails. A None return makes the follow-up regenerate every definition, so both failures are
        caught broadly on purpose: over-regenerating is acceptable, leaving an artifact stale is not.
        """
        if not config.SETTINGS.main.selective_execution_after_merge:
            return None
        try:
            diff_summary = self.diff_serializer.serialize(
                root=branch_diff, target_branch_name=self.destination_branch.name
            )
        except Exception:
            self.log.exception("Failed to serialize merge diff summary; falling back to full regeneration")
            return None
        try:
            await self.diff_summary_cache.set(diff_id=branch_diff.uuid, diff_summary=diff_summary)
            return branch_diff.uuid
        except Exception:
            self.log.exception("Failed to cache merge diff summary; falling back to full regeneration")
            return None
