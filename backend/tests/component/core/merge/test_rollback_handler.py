from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from infrahub import lock
from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.diff.merger.merger import DiffMerger
from infrahub.core.initialization import create_branch
from infrahub.core.merge.application_closer import MergeApplicationCloser
from infrahub.core.merge.rollback_handler import MergeRollbackHandler, PreMergeState
from infrahub.core.merge.schema_realigner import DestinationSchemaRealigner
from infrahub.core.merge.state_restorer import MergeStateRestorer
from infrahub.core.merge.stored_schema_reader import DatabaseStoredSchemaReader
from infrahub.core.merge.write_blocker import MergeProtection, MergeProtectionState, MergeWriteBlocker
from infrahub.core.registry import registry
from infrahub.core.schema_change.factory import build_merge_application_repository
from infrahub.core.timestamp import Timestamp
from infrahub.lock import GLOBAL_SCHEMA_LOCK
from tests.adapters.cache import MemoryCache
from tests.adapters.log import FakeLogger
from tests.helpers.schema.wheeled_car import CAR_ONLY_SCHEMA, WHEELED_CAR_SCHEMA
from tests.helpers.schema_load import load_schema_on_branch

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.models import SchemaBranchHash
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase


class _RecordingDiffMerger(DiffMerger):
    """A diff merger whose graph writes, if any, are already reverted; it records the locks its rollback runs under."""

    def __init__(self, has_started: bool) -> None:
        self._started = has_started
        self.schema_lock_held_during_rollback: bool | None = None

    @property
    def has_started(self) -> bool:
        """Whether the merge is reported as having begun writing, as set by the test."""
        return self._started

    async def revert(self, *, started_at: Timestamp, step_timestamps: Sequence[Timestamp]) -> None:
        """Record whether the global schema lock is held, without reverting anything."""
        self.schema_lock_held_during_rollback = lock.registry.get(name=GLOBAL_SCHEMA_LOCK).is_held_by_current_task()


@dataclass
class _CapturedMain:
    source_branch: Branch
    cached_main: Branch
    pre_merge_state: PreMergeState
    schema_before_load: SchemaBranch
    hash_before_load: SchemaBranchHash
    hash_after_load: str


class TestRollbackAfterASchemaLoad:
    """A schema load on main commits, then the merge captures main, writes and fails."""

    async def _commit_a_schema_load_then_capture(self, db: InfrahubDatabase, default_branch: Branch) -> _CapturedMain:
        """Commit a schema load that adds a generic on main, then capture main as the merge does under the lock."""
        await load_schema_on_branch(db=db, branch=default_branch, schema=CAR_ONLY_SCHEMA)
        schema_before_load = registry.schema.get_schema_branch(name=default_branch.name).duplicate()
        hash_before_load = (await Branch.get_by_name(db=db, name=default_branch.name)).active_schema_hash
        source_branch = await create_branch(branch_name="feature", db=db)

        await load_schema_on_branch(db=db, branch=default_branch, schema=WHEELED_CAR_SCHEMA)
        cached_main = await Branch.get_by_name(db=db, name=default_branch.name)
        pre_merge_state = PreMergeState(
            captured_at=Timestamp(),
            target_schema_changed_at=cached_main.schema_changed_at,
            source_branched_from=source_branch.get_branched_from(),
        )
        assert cached_main.active_schema_hash.main != hash_before_load.main
        return _CapturedMain(
            source_branch=source_branch,
            cached_main=cached_main,
            pre_merge_state=pre_merge_state,
            schema_before_load=schema_before_load,
            hash_before_load=hash_before_load,
            hash_after_load=cached_main.active_schema_hash.main,
        )

    async def _write_a_merge_schema_update(
        self, db: InfrahubDatabase, default_branch: Branch, captured: _CapturedMain
    ) -> None:
        """Leave the hash, timestamp and registry a merge schema update writes, for a schema the revert removed."""
        stored = await Branch.get_by_name(db=db, name=default_branch.name)
        stored.schema_hash = captured.hash_before_load
        stored.schema_changed_at = Timestamp().to_string()
        await stored.save(db=db)
        registry.schema.set_schema_branch(name=default_branch.name, schema=captured.schema_before_load)

    def _handler(
        self, db: InfrahubDatabase, source_branch: Branch, target_branch: Branch, diff_merger: DiffMerger
    ) -> MergeRollbackHandler:
        """Build a rollback handler on the test's registry, with a write protection kept in memory."""
        return MergeRollbackHandler(
            target_branch=target_branch,
            graph_reverter=diff_merger,
            schema_manager=registry.schema,
            schema_realigner=DestinationSchemaRealigner(
                db=db, schema_reader=DatabaseStoredSchemaReader(db=db, schema_manager=registry.schema)
            ),
            application_closer=MergeApplicationCloser(merge_applications=build_merge_application_repository(db=db)),
            state_restorer=MergeStateRestorer(
                db=db,
                source_branch=source_branch,
                merge_write_blocker=MergeWriteBlocker(cache=MemoryCache()),
                logger=FakeLogger(),
            ),
        )

    async def test_refused_before_writing_leaves_the_schema_state_alone(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        register_core_schema_db: None,
    ) -> None:
        """A merge refused before the graph merge wrote anything keeps the registry schema, without a reload."""
        captured = await self._commit_a_schema_load_then_capture(db=db, default_branch=default_branch)
        stored_before = await Branch.get_by_name(db=db, name=default_branch.name)
        registry_schema_before = registry.schema.get_schema_branch(name=default_branch.name)
        diff_merger = _RecordingDiffMerger(has_started=False)

        restored = await self._handler(
            db=db,
            source_branch=captured.source_branch,
            target_branch=captured.cached_main,
            diff_merger=diff_merger,
        ).rollback(step_timestamps=[], pre_merge_state=captured.pre_merge_state, application=None, user_id="")

        assert restored is True
        assert diff_merger.schema_lock_held_during_rollback is True
        stored_main = await Branch.get_by_name(db=db, name=default_branch.name)
        assert stored_main.schema_hash == stored_before.schema_hash
        assert stored_main.schema_changed_at == stored_before.schema_changed_at
        assert registry.schema.get_schema_branch(name=default_branch.name) is registry_schema_before

    async def test_failed_after_writing_realigns_main_with_the_captured_schema(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        register_core_schema_db: None,
    ) -> None:
        """The hash, timestamp and registry the merge wrote are replaced by those of the schema the revert restored."""
        captured = await self._commit_a_schema_load_then_capture(db=db, default_branch=default_branch)
        await self._write_a_merge_schema_update(db=db, default_branch=default_branch, captured=captured)
        merge_written = await Branch.get_by_name(db=db, name=default_branch.name)
        assert merge_written.schema_changed_at != captured.pre_merge_state.target_schema_changed_at
        diff_merger = _RecordingDiffMerger(has_started=True)

        restored = await self._handler(
            db=db,
            source_branch=captured.source_branch,
            target_branch=captured.cached_main,
            diff_merger=diff_merger,
        ).rollback(step_timestamps=[], pre_merge_state=captured.pre_merge_state, application=None, user_id="")

        assert restored is True
        assert diff_merger.schema_lock_held_during_rollback is True
        stored_main = await Branch.get_by_name(db=db, name=default_branch.name)
        assert stored_main.active_schema_hash.main == captured.hash_after_load
        assert stored_main.schema_changed_at == captured.pre_merge_state.target_schema_changed_at
        main_schema = registry.schema.get_schema_branch(name=default_branch.name)
        assert sorted(main_schema.get_node(name="TestCar").attribute_names) == ["name", "wheel_count"]
        assert registry.branch[default_branch.name].active_schema_hash.main == captured.hash_after_load
        assert captured.cached_main.active_schema_hash.main == captured.hash_after_load
        assert captured.cached_main.schema_changed_at == captured.pre_merge_state.target_schema_changed_at


class _WriteBlockerFailingToLift(MergeWriteBlocker):
    """Sets and reads the write protection, and fails to delete it as a cache that does not answer does."""

    async def delete(self) -> None:
        raise RuntimeError("The cache did not answer")


async def test_branch_is_open_and_the_rollback_complete_when_the_lift_of_the_write_protection_fails(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_schema_db: None,
) -> None:
    """The protection that stays is lifted by the periodic scan, since no branch is merging, and no recovery runs."""
    source_branch = await create_branch(branch_name="feature", db=db)
    source_branch.status = BranchStatus.MERGING
    await source_branch.save(db=db)
    cache = MemoryCache()
    merge_write_blocker = _WriteBlockerFailingToLift(cache=cache)
    await merge_write_blocker.set(branch=source_branch.name, state=MergeProtectionState.MERGING)
    handler = MergeRollbackHandler(
        target_branch=default_branch,
        graph_reverter=_RecordingDiffMerger(has_started=False),
        schema_manager=registry.schema,
        schema_realigner=DestinationSchemaRealigner(
            db=db, schema_reader=DatabaseStoredSchemaReader(db=db, schema_manager=registry.schema)
        ),
        application_closer=MergeApplicationCloser(merge_applications=build_merge_application_repository(db=db)),
        state_restorer=MergeStateRestorer(
            db=db, source_branch=source_branch, merge_write_blocker=merge_write_blocker, logger=FakeLogger()
        ),
    )

    restored = await handler.rollback(
        step_timestamps=[],
        pre_merge_state=PreMergeState(
            captured_at=Timestamp(),
            target_schema_changed_at=default_branch.schema_changed_at,
            source_branched_from=source_branch.get_branched_from(),
        ),
        application=None,
        user_id="",
    )

    assert restored is True
    assert (await Branch.get_by_name(db=db, name=source_branch.name)).status is BranchStatus.OPEN
    assert await merge_write_blocker.get() == MergeProtection(
        branch=source_branch.name, state=MergeProtectionState.MERGING
    )
