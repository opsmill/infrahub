from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING
from uuid import uuid4

import pytest

from infrahub import config, lock
from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.context import InfrahubContext
from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.changelog.models import NodeChangelog
from infrahub.core.constants import DiffAction
from infrahub.core.diff.ipam_diff_parser import IpamDiffParser
from infrahub.core.diff.model.path import BranchTrackingId, EnrichedDiffRoot
from infrahub.core.diff.repository.repository import DiffRepository
from infrahub.core.diff.summary_cache import DiffSummaryCache
from infrahub.core.diff.summary_serializer import DiffSummarySerializer
from infrahub.core.initialization import create_branch
from infrahub.core.merge.builder import build_branch_merge_orchestrator
from infrahub.core.merge.graph_merger import GraphMerger
from infrahub.core.merge.orchestrator import BranchMergeOrchestrator
from infrahub.core.merge.post_merge import PostMergeDispatcher
from infrahub.core.merge.repository_import_guard import RepositoryImportGuard
from infrahub.core.merge.rollback_handler import MergeRollbackHandler, PreMergeState
from infrahub.core.merge.schema_analyzer import MergeSchemaAnalyzer
from infrahub.core.merge.start_gate import MergeStartGate
from infrahub.core.merge.write_blocker import MergeProtection, MergeProtectionState, MergeWriteBlocker
from infrahub.core.registry import registry
from infrahub.core.rollback import GraphRollbacker
from infrahub.core.schema.update_coordinator import SchemaUpdateCoordinator
from infrahub.core.timestamp import Timestamp
from infrahub.events.node_action import NodeMutatedEvent
from infrahub.git.sync_status import RepositoryBranchSyncStatus, RepositoryBranchSyncStatusReader
from infrahub.services.adapters.workflow.local import WorkflowLocalExecution
from infrahub.workers.dependencies import build_component, build_event_service
from tests.adapters.cache import MemoryCache
from tests.adapters.event import MemoryInfrahubEvent
from tests.component.core.diff.merge._ownership import OWNERS_FIELD, load_owner_dataset, set_owners
from tests.helpers.component import build_worker_component
from tests.helpers.dependency_override import override_dependency
from tests.helpers.schema.wheeled_car import CAR_ONLY_SCHEMA, WHEELED_CAR_SCHEMA
from tests.helpers.schema_load import load_schema_on_branch

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Generator, Sequence

    from fast_depends import Provider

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


class _SchemaObservingGraphMerger(GraphMerger):
    """Graph merger that records the destination schema it would merge against, then fails."""

    def __init__(self, destination_branch: Branch) -> None:
        self._destination_branch = destination_branch
        self.destination_hash_during_merge: str | None = None
        self.destination_generics_during_merge: list[str] = []
        self.merge_at: Timestamp | None = None

    async def merge(self, at: Timestamp, user_id: str = "") -> None:
        self.merge_at = at
        self.destination_hash_during_merge = self._destination_branch.active_schema_hash.main
        self.destination_generics_during_merge = registry.schema.get_schema_branch(
            name=self._destination_branch.name
        ).generic_names
        raise RuntimeError("graph merge failed")


class _SignallingCache(MemoryCache):
    """Memory cache that signals the first write, such as the merge publishing its write protection."""

    def __init__(self) -> None:
        super().__init__()
        self.written = asyncio.Event()

    async def set(self, key: str, value: str, expires: int | None = None, not_exists: bool = False) -> bool | None:
        result = await super().set(key=key, value=value, expires=expires, not_exists=not_exists)
        self.written.set()
        return result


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


class _RecordingRollbackHandler(MergeRollbackHandler):
    def __init__(self) -> None:
        self.calls = 0
        self.pre_merge_states: list[PreMergeState] = []

    async def rollback(
        self,
        *,
        pre_merge_state: PreMergeState,
        user_id: str,
    ) -> bool:
        self.calls += 1
        self.pre_merge_states.append(pre_merge_state)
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
        self, *, diff: EnrichedDiffRoot, db: InfrahubDatabase, branch: Branch, merge_at: Timestamp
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
        graph_merger: GraphMerger,
    ) -> None:
        self.merge_write_blocker = merge_write_blocker
        self.steps = steps
        self.graph_merger = graph_merger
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
                workflow=WorkflowLocalExecution(),
            ),
            rollback_handler=self.rollback_handler,
            post_merge_dispatcher=self.post_merge_dispatcher,
            merge_write_blocker=merge_write_blocker,
            merge_start_gate=MergeStartGate(
                merge_write_blocker=merge_write_blocker,
                repository_import_guard=RepositoryImportGuard(status_reader=_NoRepositoryStatusReader()),
            ),
            ipam_diff_parser=_EmptyIpamDiffParser(),
            diff_repository=_StaticDiffRepository(diff=self.diff),
            diff_serializer=serializer,
            diff_summary_cache=DiffSummaryCache(cache=cache, serializer=serializer, key_namespace="branch_merge"),
            changelog_collector_factory=self.collector_factory,
        )


@pytest.fixture
async def held_graph_lock() -> AsyncGenerator[asyncio.Event]:
    """Hold the global graph lock from another task until the test sets the yielded event, or until teardown."""
    graph_lock_held = asyncio.Event()
    release_graph_lock = asyncio.Event()

    async def hold_graph_lock() -> None:
        async with lock.registry.global_graph_lock():
            graph_lock_held.set()
            await release_graph_lock.wait()

    holder_task = asyncio.create_task(hold_graph_lock())
    await asyncio.wait_for(graph_lock_held.wait(), timeout=30)
    yield release_graph_lock
    release_graph_lock.set()
    await holder_task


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
        graph_merger = _ProbingGraphMerger(merge_write_blocker=merge_write_blocker)
        harness = _Harness(
            db=db,
            source_branch=source_branch,
            destination_branch=default_branch,
            collector=collector,
            merge_write_blocker=merge_write_blocker,
            cache=cache,
            steps=steps,
            graph_merger=graph_merger,
        )

        await harness.orchestrator.merge(context=_context(default_branch))

        # The graph merge ran under protection, and the collection ran after it was lifted.
        assert graph_merger.protection_during_merge == MergeProtection(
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
            graph_merger=_ProbingGraphMerger(merge_write_blocker=merge_write_blocker),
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


class TestMergeFailingBeforeTheCapture:
    async def test_lifts_the_write_protection_without_a_rollback(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        car_person_schema: SchemaBranch,
        held_graph_lock: asyncio.Event,
    ) -> None:
        """A merge cancelled while it waits for the graph lock wrote nothing, so it only lifts the write protection."""
        source_branch = await create_branch(branch_name="feature", db=db)
        cache = _SignallingCache()
        merge_write_blocker = MergeWriteBlocker(cache=cache)
        harness = _Harness(
            db=db,
            source_branch=source_branch,
            destination_branch=default_branch,
            collector=_RaisingChangelogCollector(),
            merge_write_blocker=merge_write_blocker,
            cache=cache,
            steps=[],
            graph_merger=_ProbingGraphMerger(merge_write_blocker=merge_write_blocker),
        )

        merge_task = asyncio.create_task(harness.orchestrator.merge(context=_context(default_branch)))
        await asyncio.wait_for(cache.written.wait(), timeout=30)
        merge_task.cancel()

        with pytest.raises(asyncio.CancelledError, match=r"^$"):
            await merge_task

        assert await merge_write_blocker.get() is None
        assert harness.rollback_handler.calls == 0


class TestMergeAfterAConcurrentSchemaLoad:
    """A schema load on main can commit while the merge waits for the graph lock, unseen by this worker's cache."""

    async def test_merge_works_against_the_schema_committed_while_it_waited(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        register_core_schema_db: None,
    ) -> None:
        await load_schema_on_branch(db=db, branch=default_branch, schema=CAR_ONLY_SCHEMA)
        source_branch = await create_branch(branch_name="feature", db=db)
        cached_main = await Branch.get_by_name(db=db, name=default_branch.name)
        cached_main_schema = registry.schema.get_schema_branch(name=default_branch.name).duplicate()

        await load_schema_on_branch(db=db, branch=default_branch, schema=WHEELED_CAR_SCHEMA)
        main_after_load = await Branch.get_by_name(db=db, name=default_branch.name)
        hash_of_committed_load = main_after_load.active_schema_hash.main
        assert hash_of_committed_load != cached_main.active_schema_hash.main
        assert main_after_load.schema_changed_at != cached_main.schema_changed_at

        # This worker has not refreshed since the load committed
        registry.schema.set_schema_branch(name=default_branch.name, schema=cached_main_schema)
        registry.branch[default_branch.name] = cached_main
        cached_generics = registry.schema.get_schema_branch(name=default_branch.name).generic_names
        assert {name for name in cached_generics if name.startswith("Test")} == set()

        cache = MemoryCache()
        merge_write_blocker = MergeWriteBlocker(cache=cache)
        graph_merger = _SchemaObservingGraphMerger(destination_branch=cached_main)
        harness = _Harness(
            db=db,
            source_branch=source_branch,
            destination_branch=cached_main,
            collector=_RaisingChangelogCollector(),
            merge_write_blocker=merge_write_blocker,
            cache=cache,
            steps=[],
            graph_merger=graph_merger,
        )

        with pytest.raises(RuntimeError, match=r"^graph merge failed$"):
            await harness.orchestrator.merge(context=_context(default_branch))

        assert graph_merger.destination_hash_during_merge == hash_of_committed_load
        assert {name for name in graph_merger.destination_generics_during_merge if name.startswith("Test")} == {
            "TestWheeled"
        }
        assert len(harness.rollback_handler.pre_merge_states) == 1
        pre_merge_state = harness.rollback_handler.pre_merge_states[0]
        assert pre_merge_state.destination_schema.get_hash_full().main == hash_of_committed_load
        assert pre_merge_state.destination_schema_changed_at == main_after_load.schema_changed_at
        assert cached_main.schema_changed_at == main_after_load.schema_changed_at
        stored_source = await Branch.get_by_name(db=db, name=source_branch.name)
        assert stored_source.pre_merge_destination_schema_changed_at == main_after_load.schema_changed_at
        assert {name for name in pre_merge_state.destination_schema.generic_names if name.startswith("Test")} == {
            "TestWheeled"
        }

    async def test_merge_start_is_stamped_after_a_schema_load_committed_while_it_waited(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        register_core_schema_db: None,
        held_graph_lock: asyncio.Event,
    ) -> None:
        """A schema load that commits while the merge waits for the graph lock must stay out of the rollback range."""
        await load_schema_on_branch(db=db, branch=default_branch, schema=CAR_ONLY_SCHEMA)
        source_branch = await create_branch(branch_name="feature", db=db)
        cached_main = await Branch.get_by_name(db=db, name=default_branch.name)

        cache = _SignallingCache()
        merge_write_blocker = MergeWriteBlocker(cache=cache)
        graph_merger = _SchemaObservingGraphMerger(destination_branch=cached_main)
        harness = _Harness(
            db=db,
            source_branch=source_branch,
            destination_branch=cached_main,
            collector=_RaisingChangelogCollector(),
            merge_write_blocker=merge_write_blocker,
            cache=cache,
            steps=[],
            graph_merger=graph_merger,
        )

        merge_task = asyncio.create_task(harness.orchestrator.merge(context=_context(default_branch)))
        await asyncio.wait_for(cache.written.wait(), timeout=30)
        async with db.start_session() as load_db:
            await load_schema_on_branch(db=load_db, branch=default_branch, schema=WHEELED_CAR_SCHEMA)
            main_after_load = await Branch.get_by_name(db=load_db, name=default_branch.name)
        held_graph_lock.set()

        with pytest.raises(RuntimeError, match=r"^graph merge failed$"):
            await merge_task

        assert graph_merger.merge_at is not None
        assert main_after_load.schema_changed_at is not None
        assert graph_merger.merge_at > Timestamp(main_after_load.schema_changed_at)


class TestMergeChangelogOfOwners:
    """The node events of a merge record only the owner changes that the merge writes on the default branch."""

    @pytest.mark.usefixtures("workflow_recorder", "register_core_models_schema")
    async def test_events_leave_out_the_owners_that_the_default_branch_already_held(
        self, db: InfrahubDatabase, default_branch: Branch, dependency_provider: Provider, memory_cache: MemoryCache
    ) -> None:
        dataset = await load_owner_dataset(db=db, default_branch=default_branch)
        tenant_id, rack_id = dataset.ids["tenant-a"], dataset.ids["rack-a"]
        for node_id in (tenant_id, rack_id):
            await set_owners(db=db, branch=default_branch, node_id=node_id, owner_ids=dataset.owners(("dc-emea",)))
        source_branch = await create_branch(db=db, branch_name="owner-events")
        for write_branch in (default_branch, source_branch):
            await set_owners(
                db=db,
                branch=write_branch,
                node_id=tenant_id,
                owner_ids=dataset.owners(("dc-emea", "network-emea")),
            )
        await set_owners(db=db, branch=source_branch, node_id=rack_id, owner_ids=dataset.owners(("security",)))

        event_service = MemoryInfrahubEvent()
        component = await build_worker_component(db=db, cache=memory_cache)
        with (
            override_dependency(build_event_service, lambda: event_service, dependency_provider=dependency_provider),
            override_dependency(build_component, lambda: component, dependency_provider=dependency_provider),
        ):
            orchestrator = await build_branch_merge_orchestrator(
                db=db, source_branch=source_branch, destination_branch=default_branch
            )
            await orchestrator.merge(context=_context(default_branch))

        owner_changes = {
            event.node_id: (attribute.value_previous, attribute.value)
            for event in event_service.events
            if isinstance(event, NodeMutatedEvent)
            and (attribute := event.changelog.attributes.get(OWNERS_FIELD)) is not None
        }
        assert owner_changes == {rack_id: (dataset.owner_list(("dc-emea",)), dataset.owner_list(("security",)))}
