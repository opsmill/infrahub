from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from opentelemetry import trace

from infrahub import config, lock
from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.diff.model.path import BranchTrackingId
from infrahub.core.registry import registry
from infrahub.core.schema.update_coordinator import MigrationExecutor
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import MergeRecoveryRequiredError, MergeRefusedError
from infrahub.log import get_logger

from .rollback_handler import PreMergeState
from .write_blocker import MergeProtectionState

if TYPE_CHECKING:
    from collections.abc import Sequence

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
    from infrahub.core.schema.update_coordinator import SchemaUpdateCoordinator
    from infrahub.database import InfrahubDatabase
    from infrahub.log import InfrahubLogger

    from .graph_merger import GraphMerger
    from .post_merge import PostMergeDispatcher
    from .rollback_handler import MergeRollbackHandler
    from .schema_analyzer import MergeSchemaAnalyzer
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


class ChangelogCollector(Protocol):
    """Turns a branch diff into the per-node changelogs the merge event carries."""

    async def collect_changelogs(self) -> Sequence[tuple[DiffAction, NodeChangelog]]: ...


class ChangelogCollectorFactory(Protocol):
    """Builds a changelog collector for a diff, reading the graph through the given database and branch."""

    def __call__(self, *, diff: EnrichedDiffRoot, db: InfrahubDatabase, branch: Branch) -> ChangelogCollector: ...


class BranchMergeOrchestrator:
    """Drive a branch merge: pre-checks, graph merge, migrations, status transitions, follow-ups."""

    def __init__(
        self,
        db: InfrahubDatabase,
        source_branch: Branch,
        destination_branch: Branch,
        graph_merger: GraphMerger,
        schema_analyzer: MergeSchemaAnalyzer,
        schema_manager: SchemaManager,
        schema_update_coordinator: SchemaUpdateCoordinator,
        rollback_handler: MergeRollbackHandler,
        post_merge_dispatcher: PostMergeDispatcher,
        merge_write_blocker: MergeWriteBlocker,
        merge_start_gate: MergeStartGate,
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
        self.schema_analyzer = schema_analyzer
        self.schema_manager = schema_manager
        self.schema_update_coordinator = schema_update_coordinator
        self.rollback_handler = rollback_handler
        self.post_merge_dispatcher = post_merge_dispatcher
        self.merge_write_blocker = merge_write_blocker
        self.merge_start_gate = merge_start_gate
        self.ipam_diff_parser = ipam_diff_parser
        self.diff_repository = diff_repository
        self.diff_serializer = diff_serializer
        self.diff_summary_cache = diff_summary_cache
        self.changelog_collector_factory = changelog_collector_factory
        self.log = logger or get_logger()

    async def merge(self, *, context: InfrahubContext, proposed_change_id: str | None = None) -> None:
        user_id = context.account.account_id

        refuse_merge_under_protection(
            protection=await self.merge_write_blocker.get(), source_branch=self.source_branch.name
        )

        # Publish the shared write-protection key before any graph write
        await self.merge_start_gate.block_writes(branch=self.source_branch)

        schema_diff: SchemaDiff | None = None
        schema_updated_hash: str | None = None
        pre_merge_state: PreMergeState | None = None

        try:
            self.log.info("Acquiring global graph lock for merge")
            async with lock.registry.global_graph_lock():
                self.log.info("Global graph lock acquired for merge")
                # Under the graph lock, which includes the schema lock, so that a schema load waiting for it commits
                # before the capture and the merge start.
                pre_merge_state = await self._capture_pre_merge_state()
                merge_at = pre_merge_state.captured_at
                await self._record_merge_start(merge_at=merge_at, user_id=user_id)
                with trace.get_tracer(__name__).start_as_current_span("merge.graph_merge"):
                    await self.graph_merger.merge(at=merge_at, user_id=user_id)

            self.log.info("Loading enriched diff")
            with trace.get_tracer(__name__).start_as_current_span("merge.load_diff"):
                branch_diff = await self.diff_repository.get_one(
                    diff_branch_name=self.source_branch.name,
                    tracking_id=BranchTrackingId(name=self.source_branch.name),
                )

            if await self.schema_analyzer.has_schema_changes():
                self.log.info("Applying schema migrations after merge")
                # Schema nodes were already written by the graph merge; load that post-merge schema
                # and apply only the migrations it implies. Rollback is deferred to the merge handler.
                candidate_schema = await self.schema_manager.load_schema_from_db(
                    db=self.db, branch=self.destination_branch
                )
                # Scope for the post-merge derived-value refresh: what the merge changed on the destination.
                schema_diff = pre_merge_state.destination_schema.diff(other=candidate_schema)
                schema_updated_hash = candidate_schema.get_hash()
                migrations = await self.schema_analyzer.calculate_migrations(target_schema=candidate_schema)
                await self.schema_update_coordinator.execute(
                    branch=self.destination_branch,
                    origin_schema=pre_merge_state.destination_schema,
                    rollback_schema=pre_merge_state.destination_schema,
                    candidate_schema=candidate_schema,
                    at=merge_at,
                    context=context,
                    migration_executor=MigrationExecutor.WORKFLOW,
                    migrations=migrations,
                    update_db=False,
                    update_registry=True,
                    user_id=user_id,
                    manage_rollback=False,
                )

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
            self.log.error("Merge failed, beginning rollback", extra={"error": str(exc)})
            await self.rollback_handler.rollback(
                pre_merge_state=pre_merge_state,
                user_id=user_id,
            )
            raise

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
            ipam_node_details=ipam_node_details,
            branch_diff=branch_diff,
            schema_diff=schema_diff,
            schema_hash=schema_updated_hash,
        )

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

        The destination branch is read from the database. When it has no hash, or its hash equals the cached one, the
        registry schema is captured. Otherwise the destination schema is loaded in full from the database and set in the
        registry. The captured hash is the one computed from the captured schema, so that it describes that schema even
        when the database hash does not.
        """
        db_branch = await Branch.get_by_name(db=self.db, name=self.destination_branch.name)
        db_hash = db_branch.schema_hash
        cached_hash = self.destination_branch.schema_hash
        if db_hash is None or (cached_hash is not None and db_hash.main == cached_hash.main):
            destination_schema = self.schema_manager.get_schema_branch(name=self.destination_branch.name).duplicate()
            return PreMergeState(
                captured_at=Timestamp(),
                destination_schema=destination_schema,
                destination_schema_changed_at=self.destination_branch.schema_changed_at,
                destination_schema_hash=cached_hash,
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
            destination_schema=db_schema.duplicate(),
            destination_schema_changed_at=db_branch.schema_changed_at,
            destination_schema_hash=db_schema.get_hash_full(),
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
