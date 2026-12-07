from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING
from uuid import uuid4

import pytest

from infrahub import config
from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.context import InfrahubContext
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.changelog.models import NodeChangelog
from infrahub.core.constants import DiffAction, SchemaPathType
from infrahub.core.diff.ipam_diff_parser import IpamDiffParser
from infrahub.core.diff.model.path import BranchTrackingId, EnrichedDiffRoot
from infrahub.core.diff.repository.repository import DiffRepository
from infrahub.core.diff.summary_cache import DiffSummaryCache
from infrahub.core.diff.summary_serializer import DiffSummarySerializer
from infrahub.core.initialization import create_branch
from infrahub.core.merge.graph_merger import GraphMerger
from infrahub.core.merge.orchestrator import BranchMergeOrchestrator
from infrahub.core.merge.post_merge import PostMergeDispatcher
from infrahub.core.merge.repository_import_guard import RepositoryImportGuard
from infrahub.core.merge.rollback_handler import MergeRollbackHandler, PreMergeState
from infrahub.core.merge.schema_analyzer import MergeSchemaAnalyzer
from infrahub.core.merge.start_gate import MergeStartGate
from infrahub.core.merge.write_blocker import MergeProtection, MergeProtectionState, MergeWriteBlocker
from infrahub.core.path import SchemaPath
from infrahub.core.registry import registry
from infrahub.core.rollback import GraphRollbacker
from infrahub.core.schema.migration_runner import MigrationExecutor, SchemaUpdateMigrationRunner
from infrahub.core.schema.update_coordinator import SchemaUpdateCoordinator
from infrahub.core.schema_change.enums import SchemaChangeValidationResult
from infrahub.core.schema_change.replay.validation_runner import ValidationOutcome
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import (
    MergeFailedError,
    MergeFinalCheckFailedError,
    MergeRefusedError,
    MergeSchemaStepFailedError,
)
from infrahub.git.sync_status import RepositoryBranchSyncStatus, RepositoryBranchSyncStatusReader
from infrahub.services.adapters.workflow.local import WorkflowLocalExecution
from tests.adapters.cache import MemoryCache

if TYPE_CHECKING:
    from collections.abc import Generator, Sequence

    from infrahub.core.branch import Branch
    from infrahub.core.diff.model.path import TrackingId
    from infrahub.core.diff.query.filters import EnrichedDiffQueryFilters
    from infrahub.core.ipam.model import IpamNodeDetails
    from infrahub.core.models import SchemaDiff
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase


class _ProbingGraphMerger(GraphMerger):
    """Graph merger that writes nothing and records the write protection in force while it runs."""

    def __init__(self, merge_write_blocker: MergeWriteBlocker) -> None:
        self._merge_write_blocker = merge_write_blocker
        self.protection_during_merge: MergeProtection | None = None

    async def merge(self, at: Timestamp, user_id: str = "") -> None:
        self.protection_during_merge = await self._merge_write_blocker.get()


class _RaisingGraphMerger(GraphMerger):
    """Graph merger that writes nothing and raises the error it was built with."""

    def __init__(self, error: BaseException) -> None:
        self._error = error

    async def merge(self, at: Timestamp, user_id: str = "") -> None:
        raise self._error


class _NoSchemaChangeAnalyzer(MergeSchemaAnalyzer):
    def __init__(self) -> None:
        pass

    async def has_schema_changes(self) -> bool:
        return False


class _NoRepositoryStatusReader(RepositoryBranchSyncStatusReader):
    def __init__(self) -> None:
        pass

    async def list_statuses_on_branch(self, branch: Branch) -> list[RepositoryBranchSyncStatus]:
        return []


class _StaticDiffRepository(DiffRepository):
    """Serves one prebuilt diff and treats the post-merge diff bookkeeping as done."""

    def __init__(self, diff: EnrichedDiffRoot) -> None:
        self._diff = diff

    async def get_one(
        self,
        diff_branch_name: str,
        tracking_id: TrackingId | None = None,
        diff_id: str | None = None,
        filters: EnrichedDiffQueryFilters | None = None,
        include_parents: bool = True,
    ) -> EnrichedDiffRoot:
        return self._diff

    async def mark_tracking_ids_merged(self, tracking_ids: list[TrackingId]) -> None:
        pass

    async def freeze_diffs_for_branch(self, branch_name: str) -> None:
        pass


class _EmptyIpamDiffParser(IpamDiffParser):
    def __init__(self) -> None:
        pass

    async def get_changed_ipam_node_details(
        self, source_branch_name: str, target_branch_name: str
    ) -> list[IpamNodeDetails]:
        return []


class _RaisingIpamDiffParser(IpamDiffParser):
    """Raises the error it was built with, at a moment of the merge that follows the graph merge."""

    def __init__(self, error: BaseException) -> None:
        self._error = error

    async def get_changed_ipam_node_details(
        self, source_branch_name: str, target_branch_name: str
    ) -> list[IpamNodeDetails]:
        raise self._error


class _RecordingRollbackHandler(MergeRollbackHandler):
    def __init__(self) -> None:
        self.calls = 0

    async def rollback(
        self,
        *,
        merge_started_at: Timestamp,
        step_timestamps: Sequence[Timestamp],
        pre_merge_state: PreMergeState,
        user_id: str,
    ) -> bool:
        self.calls += 1
        return True


class _RecordingPostMergeDispatcher(PostMergeDispatcher):
    def __init__(self, steps: list[str]) -> None:
        self._steps = steps
        self.dispatched_node_events: list[Sequence[tuple[DiffAction, NodeChangelog]]] = []

    async def run_follow_ups(
        self,
        *,
        branch: Branch,
        context: InfrahubContext,
        proposed_change_id: str | None,
        ipam_node_details: list[IpamNodeDetails] | None,
        merge_diff_cache_key: str | None = None,
    ) -> None:
        self._steps.append("follow_ups")

    async def dispatch_events(
        self,
        *,
        branch: Branch,
        proposed_change_id: str | None,
        node_events: Sequence[tuple[DiffAction, NodeChangelog]],
        context: InfrahubContext,
        schema_diff: SchemaDiff | None = None,
        schema_hash: str | None = None,
    ) -> None:
        self._steps.append("dispatch_events")
        self.dispatched_node_events.append(node_events)


class _ProbingChangelogCollector:
    """Collector that records the write protection in force when it is asked to collect."""

    def __init__(self, merge_write_blocker: MergeWriteBlocker, steps: list[str]) -> None:
        self._merge_write_blocker = merge_write_blocker
        self._steps = steps
        self.protection_during_collect: MergeProtection | None = None
        self.events = [
            (
                DiffAction.UPDATED,
                NodeChangelog(node_id=str(uuid4()), node_kind="TestCar", display_label="volt #444444"),
            )
        ]

    async def collect_changelogs(self) -> Sequence[tuple[DiffAction, NodeChangelog]]:
        self._steps.append("collect_changelogs")
        self.protection_during_collect = await self._merge_write_blocker.get()
        return self.events


class _RaisingChangelogCollector:
    async def collect_changelogs(self) -> Sequence[tuple[DiffAction, NodeChangelog]]:
        raise RuntimeError("changelog collection failed")


class _RecordingCollectorFactory:
    """Hands out one collector and records the diff and branches it was asked to collect for."""

    def __init__(self, collector: _ProbingChangelogCollector | _RaisingChangelogCollector) -> None:
        self._collector = collector
        self.diff: EnrichedDiffRoot | None = None
        self.branch: Branch | None = None

    def __call__(
        self, *, diff: EnrichedDiffRoot, db: InfrahubDatabase, branch: Branch
    ) -> _ProbingChangelogCollector | _RaisingChangelogCollector:
        self.diff = diff
        self.branch = branch
        return self._collector


def _diff_root(source_branch: Branch, destination_branch: Branch) -> EnrichedDiffRoot:
    now = Timestamp()
    return EnrichedDiffRoot(
        base_branch_name=destination_branch.name,
        diff_branch_name=source_branch.name,
        from_time=now,
        to_time=now,
        uuid=str(uuid4()),
        tracking_id=BranchTrackingId(name=source_branch.name),
    )


def _context(default_branch: Branch) -> InfrahubContext:
    return InfrahubContext.init(
        branch=default_branch,
        account=AccountSession(account_id=str(uuid4()), auth_type=AuthType.NONE),
    )


class _Harness:
    """A merge orchestrator whose collaborators write nothing and record what they were asked."""

    def __init__(
        self,
        db: InfrahubDatabase,
        source_branch: Branch,
        destination_branch: Branch,
        collector: _ProbingChangelogCollector | _RaisingChangelogCollector,
        merge_write_blocker: MergeWriteBlocker,
        cache: MemoryCache,
        steps: list[str],
        graph_merger: GraphMerger | None = None,
        ipam_diff_parser: IpamDiffParser | None = None,
    ) -> None:
        self.merge_write_blocker = merge_write_blocker
        self.steps = steps
        self.graph_merger = graph_merger or _ProbingGraphMerger(merge_write_blocker=merge_write_blocker)
        self.rollback_handler = _RecordingRollbackHandler()
        self.post_merge_dispatcher = _RecordingPostMergeDispatcher(steps=self.steps)
        self.collector_factory = _RecordingCollectorFactory(collector=collector)
        self.diff = _diff_root(source_branch=source_branch, destination_branch=destination_branch)
        serializer = DiffSummarySerializer()
        self.orchestrator = BranchMergeOrchestrator(
            db=db,
            source_branch=source_branch,
            destination_branch=destination_branch,
            graph_merger=self.graph_merger,
            schema_analyzer=_NoSchemaChangeAnalyzer(),
            schema_manager=registry.schema,
            schema_update_coordinator=SchemaUpdateCoordinator(
                db=db,
                schema_manager=registry.schema,
                rollbacker=GraphRollbacker(db=db),
                migration_runner=SchemaUpdateMigrationRunner(
                    executor=MigrationExecutor.WORKFLOW, workflow=WorkflowLocalExecution()
                ),
            ),
            rollback_handler=self.rollback_handler,
            post_merge_dispatcher=self.post_merge_dispatcher,
            merge_write_blocker=merge_write_blocker,
            merge_start_gate=MergeStartGate(
                merge_write_blocker=merge_write_blocker,
                repository_import_guard=RepositoryImportGuard(status_reader=_NoRepositoryStatusReader()),
            ),
            ipam_diff_parser=ipam_diff_parser or _EmptyIpamDiffParser(),
            diff_repository=_StaticDiffRepository(diff=self.diff),
            diff_serializer=serializer,
            diff_summary_cache=DiffSummaryCache(cache=cache, serializer=serializer, key_namespace="branch_merge"),
            changelog_collector_factory=self.collector_factory,
        )


@pytest.fixture
def full_regeneration_after_merge() -> Generator[None]:
    """Skip the diff summary capture; the merge diff here carries no nodes to summarize."""
    original = config.SETTINGS.main.selective_execution_after_merge
    config.SETTINGS.main.selective_execution_after_merge = False
    yield
    config.SETTINGS.main.selective_execution_after_merge = original


class TestMergeChangelogCollection:
    """The node changelogs of a merge are collected once it is committed and writes are allowed again."""

    async def test_collects_once_write_protection_is_lifted(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        car_person_schema: SchemaBranch,
        full_regeneration_after_merge: None,
    ) -> None:
        source_branch = await create_branch(branch_name="feature", db=db)
        cache = MemoryCache()
        merge_write_blocker = MergeWriteBlocker(cache=cache)
        steps: list[str] = []
        collector = _ProbingChangelogCollector(merge_write_blocker=merge_write_blocker, steps=steps)
        harness = _Harness(
            db=db,
            source_branch=source_branch,
            destination_branch=default_branch,
            collector=collector,
            merge_write_blocker=merge_write_blocker,
            cache=cache,
            steps=steps,
        )

        await harness.orchestrator.merge(context=_context(default_branch))

        # The graph merge ran under protection, and the collection ran after it was lifted.
        assert harness.graph_merger.protection_during_merge == MergeProtection(
            branch=source_branch.name, state=MergeProtectionState.MERGING
        )
        assert collector.protection_during_collect is None
        assert harness.steps == ["collect_changelogs", "follow_ups", "dispatch_events"]

        assert harness.collector_factory.diff is harness.diff
        assert harness.collector_factory.branch is default_branch
        assert harness.post_merge_dispatcher.dispatched_node_events == [collector.events]
        assert harness.rollback_handler.calls == 0
        assert source_branch.status == BranchStatus.MERGED

    async def test_collection_failure_propagates_but_branch_is_merged(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        car_person_schema: SchemaBranch,
        full_regeneration_after_merge: None,
    ) -> None:
        source_branch = await create_branch(branch_name="feature", db=db)
        cache = MemoryCache()
        merge_write_blocker = MergeWriteBlocker(cache=cache)
        harness = _Harness(
            db=db,
            source_branch=source_branch,
            destination_branch=default_branch,
            collector=_RaisingChangelogCollector(),
            merge_write_blocker=merge_write_blocker,
            cache=cache,
            steps=[],
        )

        with pytest.raises(RuntimeError, match="changelog collection failed"):
            await harness.orchestrator.merge(context=_context(default_branch))

        # Collection occurs after the point of no return, so it does not roll the merge back. It does
        # stop subsequent post-merge work, ensuring the failed flow remains visible and retryable.
        assert harness.rollback_handler.calls == 0
        assert source_branch.status == BranchStatus.MERGED
        assert await merge_write_blocker.get() is None
        assert harness.steps == []
        assert harness.post_merge_dispatcher.dispatched_node_events == []


NODE_VALUE = "SN-48213"
DATABASE_MESSAGE = "Neo.ClientError.Statement.SyntaxError at bolt://database:7687"
STEP_AT = Timestamp("2026-12-07T10:00:00.000001Z")


@dataclass(frozen=True)
class FailureAfterGraphMergeCase:
    name: str
    error: Exception
    expected: str


FAILURE_AFTER_GRAPH_MERGE_CASES: list[FailureAfterGraphMergeCase] = [
    FailureAfterGraphMergeCase(
        name="error_whose_text_holds_a_node_value_and_a_database_message",
        error=RuntimeError(f"Unable to convert the value '{NODE_VALUE}': {DATABASE_MESSAGE}"),
        expected="Failed to merge branch 'feature'",
    ),
    FailureAfterGraphMergeCase(
        name="failed_step",
        error=MergeSchemaStepFailedError(
            schema_change_summary="testcar_color_add",
            version=2,
            failed_part="the migration node.attribute.add",
            schema_path=SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind="TestCar", field_name="color"),
            step_timestamps=[STEP_AT],
        ),
        expected=(
            "Failed to merge branch 'feature': the schema change 'testcar_color_add' (version 2) failed in the "
            "migration node.attribute.add on schema/TestCar/color"
        ),
    ),
    FailureAfterGraphMergeCase(
        name="failed_final_check",
        error=MergeFinalCheckFailedError(
            outcomes=[
                ValidationOutcome(
                    constraint_name="attribute.unique.update",
                    schema_path=SchemaPath(
                        path_type=SchemaPathType.ATTRIBUTE,
                        schema_kind="TestCar",
                        field_name="color",
                        property_name="unique",
                    ),
                    result=SchemaChangeValidationResult.FAILED,
                    error=None,
                    failing_nodes_total=2,
                    failing_node_ids=("car-1", "car-2"),
                    failing_node_details=(f"color='{NODE_VALUE}'", f"color='{NODE_VALUE}'"),
                    causes=(),
                )
            ],
            step_timestamps=[STEP_AT],
        ),
        expected=(
            "Failed to merge branch 'feature': the final check failed: attribute.unique.update on "
            "schema/TestCar/color/unique failed for 2 nodes"
        ),
    ),
]


class TestMergeFailure:
    """What a merge raises when it fails, before and after its first write to the default branch."""

    def _harness(
        self,
        db: InfrahubDatabase,
        source_branch: Branch,
        default_branch: Branch,
        graph_merger: GraphMerger | None = None,
        ipam_diff_parser: IpamDiffParser | None = None,
    ) -> _Harness:
        cache = MemoryCache()
        merge_write_blocker = MergeWriteBlocker(cache=cache)
        steps: list[str] = []
        return _Harness(
            db=db,
            source_branch=source_branch,
            destination_branch=default_branch,
            collector=_ProbingChangelogCollector(merge_write_blocker=merge_write_blocker, steps=steps),
            merge_write_blocker=merge_write_blocker,
            cache=cache,
            steps=steps,
            graph_merger=graph_merger,
            ipam_diff_parser=ipam_diff_parser,
        )

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in FAILURE_AFTER_GRAPH_MERGE_CASES])
    async def test_failure_after_the_graph_merge_raises_one_error_chained_to_its_cause_after_the_rollback(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        car_person_schema: SchemaBranch,
        full_regeneration_after_merge: None,
        case: FailureAfterGraphMergeCase,
    ) -> None:
        source_branch = await create_branch(branch_name="feature", db=db)
        harness = self._harness(
            db=db,
            source_branch=source_branch,
            default_branch=default_branch,
            ipam_diff_parser=_RaisingIpamDiffParser(error=case.error),
        )

        with pytest.raises(MergeFailedError, match=f"^{re.escape(case.expected)}$") as raised:
            await harness.orchestrator.merge(context=_context(default_branch))

        assert raised.value.__cause__ is case.error
        assert harness.rollback_handler.calls == 1
        assert harness.steps == []

    async def test_refusal_before_the_graph_merge_keeps_its_error(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        car_person_schema: SchemaBranch,
        full_regeneration_after_merge: None,
    ) -> None:
        source_branch = await create_branch(branch_name="feature", db=db)
        refusal = MergeRefusedError("Branch feature contains conflicts with the default branch")
        harness = self._harness(
            db=db,
            source_branch=source_branch,
            default_branch=default_branch,
            graph_merger=_RaisingGraphMerger(error=refusal),
        )

        with pytest.raises(
            MergeRefusedError, match=r"^Branch feature contains conflicts with the default branch$"
        ) as raised:
            await harness.orchestrator.merge(context=_context(default_branch))

        assert raised.value is refusal
        assert harness.rollback_handler.calls == 1
        assert harness.steps == []

    async def test_failure_of_the_graph_merge_keeps_its_error_and_its_cause(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        car_person_schema: SchemaBranch,
        full_regeneration_after_merge: None,
    ) -> None:
        source_branch = await create_branch(branch_name="feature", db=db)
        cause = ValueError(f"Unable to merge the value '{NODE_VALUE}'")
        graph_merge_error = MergeFailedError(branch_name=source_branch.name)
        graph_merge_error.__cause__ = cause
        harness = self._harness(
            db=db,
            source_branch=source_branch,
            default_branch=default_branch,
            graph_merger=_RaisingGraphMerger(error=graph_merge_error),
        )

        with pytest.raises(MergeFailedError, match=r"^Failed to merge branch 'feature'$") as raised:
            await harness.orchestrator.merge(context=_context(default_branch))

        assert raised.value is graph_merge_error
        assert raised.value.__cause__ is cause
        assert harness.rollback_handler.calls == 1

    async def test_cancellation_after_the_graph_merge_stays_a_cancellation(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        car_person_schema: SchemaBranch,
        full_regeneration_after_merge: None,
    ) -> None:
        source_branch = await create_branch(branch_name="feature", db=db)
        harness = self._harness(
            db=db,
            source_branch=source_branch,
            default_branch=default_branch,
            ipam_diff_parser=_RaisingIpamDiffParser(error=asyncio.CancelledError()),
        )

        with pytest.raises(asyncio.CancelledError):
            await harness.orchestrator.merge(context=_context(default_branch))

        assert harness.rollback_handler.calls == 1
        assert harness.steps == []
