from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from infrahub.branch.status_checker import MERGE_IN_PROGRESS_MESSAGE, BranchStatusChecker
from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.merge.write_blocker import (
    MERGE_PROTECTED_CACHE_KEY,
    MergeProtectionState,
    MergeWriteBlocker,
)
from infrahub.core.schema_change.constants import (
    SCHEMA_CHANGE_STAGED_APPLY_FAILED_BLOCK_ERROR,
    SCHEMA_CHANGE_STAGED_APPLY_RUNNING_BLOCK_ERROR,
)
from infrahub.core.schema_change.staging.apply_write_blocker import (
    StagedApplyProtectionState,
    StagedApplyWriteBlocker,
)
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import (
    BranchAlreadyMergedError,
    BranchNeedsRebaseError,
    MergeInProgressError,
    StagedApplyInProgressError,
    StagedApplyRecoveryRequiredError,
)
from tests.adapters.cache import MemoryCache, UnreachableCache

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from infrahub.database import InfrahubDatabase


def _checker(db: InfrahubDatabase, blocker: MergeWriteBlocker | None = None) -> BranchStatusChecker:
    merge_write_blocker = blocker or MergeWriteBlocker(cache=MemoryCache())
    return BranchStatusChecker(
        db=db,
        merge_write_blocker=merge_write_blocker,
        apply_write_blocker=StagedApplyWriteBlocker(cache=merge_write_blocker.cache),
    )


class TestBranchStatusChecker:
    """Component tests for the write gate (it requires a real db, loaded once per class).

    Cache-key-driven gate decisions use in-memory branches; the cache-unreachable fallback is
    exercised against persisted branch statuses.
    """

    # --- basic status checks (no protection key) ---

    async def test_open_branch_passes(self, db: InfrahubDatabase) -> None:
        await _checker(db).check(branch=Branch(name="open-branch", status=BranchStatus.OPEN))

    async def test_merged_branch_raises(self, db: InfrahubDatabase) -> None:
        branch = Branch(name="merged-branch", status=BranchStatus.MERGED)
        with pytest.raises(BranchAlreadyMergedError, match=r"merged-branch.*has been merged and is read-only"):
            await _checker(db).check(branch=branch)

    async def test_check_merge_status_ignores_merging(self, db: InfrahubDatabase) -> None:
        # MERGING is gated by the shared merge-protection cache key, not by check_merge_status.
        _checker(db).check_merge_status(branch=Branch(name="merging-branch", status=BranchStatus.MERGING))

    async def test_need_rebase_raises(self, db: InfrahubDatabase) -> None:
        branch = Branch(name="rebase-branch", status=BranchStatus.NEED_REBASE)
        with pytest.raises(BranchNeedsRebaseError, match=r"rebase-branch.*must be rebased"):
            await _checker(db).check(branch=branch)

    async def test_need_upgrade_rebase_passes(self, db: InfrahubDatabase) -> None:
        await _checker(db).check(branch=Branch(name="upgrade-branch", status=BranchStatus.NEED_UPGRADE_REBASE))

    async def test_deleting_passes(self, db: InfrahubDatabase) -> None:
        await _checker(db).check(branch=Branch(name="deleting-branch", status=BranchStatus.DELETING))

    # --- cache-key-driven gates ---

    async def test_blocks_source_branch_while_protected(self, db: InfrahubDatabase) -> None:
        blocker = MergeWriteBlocker(cache=MemoryCache())
        await blocker.set(branch="feature-branch", state=MergeProtectionState.MERGING)
        branch = Branch(name="feature-branch", status=BranchStatus.MERGING)
        with pytest.raises(MergeInProgressError, match=r"feature-branch.*is being merged and is read-only") as exc:
            await _checker(db, blocker).check(branch=branch)
        assert exc.value.merging_branch == "feature-branch"

    async def test_blocks_default_branch_while_protected(self, db: InfrahubDatabase) -> None:
        blocker = MergeWriteBlocker(cache=MemoryCache())
        await blocker.set(branch="feature-branch", state=MergeProtectionState.MERGING)
        branch = Branch(name="main", status=BranchStatus.OPEN, is_default=True)
        with pytest.raises(MergeInProgressError, match=MERGE_IN_PROGRESS_MESSAGE) as exc:
            await _checker(db, blocker).check(branch=branch)
        assert exc.value.merging_branch == "feature-branch"

    async def test_unrelated_branch_writable_while_protected(self, db: InfrahubDatabase) -> None:
        blocker = MergeWriteBlocker(cache=MemoryCache())
        await blocker.set(branch="feature-branch", state=MergeProtectionState.MERGING)
        await _checker(db, blocker).check(branch=Branch(name="other-branch", status=BranchStatus.OPEN))

    async def test_block_lifts_when_key_cleared(self, db: InfrahubDatabase) -> None:
        blocker = MergeWriteBlocker(cache=MemoryCache())
        await blocker.set(branch="feature-branch", state=MergeProtectionState.MERGING)
        checker = _checker(db, blocker)
        default_branch = Branch(name="main", status=BranchStatus.OPEN, is_default=True)

        with pytest.raises(MergeInProgressError, match=MERGE_IN_PROGRESS_MESSAGE):
            await checker.check(branch=default_branch)

        await blocker.delete()
        await checker.check(branch=default_branch)

    # --- cache-unreachable fallback to the durable DB status ---

    async def test_cache_unreachable_no_merge_allows_default(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch
    ) -> None:
        """A cache outage with no merge in progress must not freeze the default branch."""
        checker = _checker(db, MergeWriteBlocker(cache=UnreachableCache()))
        await checker.check(branch=default_branch_scope_class)

    @pytest.fixture
    async def persisted_merging_branch(self, db: InfrahubDatabase) -> AsyncGenerator[Branch]:
        """A branch persisted in MERGING; reset to OPEN on teardown so the class-shared db stays clean."""
        branch = Branch(
            name="status-checker-db-merging", status=BranchStatus.MERGING, branched_from=Timestamp().to_string()
        )
        await branch.save(db=db)
        yield branch
        branch.status = BranchStatus.OPEN
        await branch.save(db=db)

    async def test_cache_unreachable_with_merge_blocks_via_db(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, persisted_merging_branch: Branch
    ) -> None:
        open_branch = Branch(
            name="status-checker-db-open", status=BranchStatus.OPEN, branched_from=Timestamp().to_string()
        )
        await open_branch.save(db=db)
        checker = _checker(db, MergeWriteBlocker(cache=UnreachableCache()))

        with pytest.raises(MergeInProgressError, match=MERGE_IN_PROGRESS_MESSAGE) as default_exc:
            await checker.check(branch=default_branch_scope_class)
        assert default_exc.value.merging_branch == "status-checker-db-merging"

        with pytest.raises(
            MergeInProgressError, match=r"status-checker-db-merging.*is being merged and is read-only"
        ) as source_exc:
            await checker.check(branch=persisted_merging_branch)
        assert source_exc.value.merging_branch == "status-checker-db-merging"

        await checker.check(branch=open_branch)

    # --- malformed cache value fails closed onto the durable DB status ---

    async def test_malformed_key_with_merge_blocks_via_db(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, persisted_merging_branch: Branch
    ) -> None:
        """A corrupt protection key must not lift the block while a merge is genuinely in progress."""
        cache = MemoryCache()
        blocker = MergeWriteBlocker(cache=cache)
        await cache.set(MERGE_PROTECTED_CACHE_KEY, "garbage-without-separator")
        checker = _checker(db, blocker)

        with pytest.raises(MergeInProgressError, match=MERGE_IN_PROGRESS_MESSAGE) as exc:
            await checker.check(branch=default_branch_scope_class)
        assert exc.value.merging_branch == "status-checker-db-merging"

    async def test_malformed_key_no_merge_allows_default(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch
    ) -> None:
        """A corrupt key with no merge in the DB must not freeze the default branch."""
        cache = MemoryCache()
        blocker = MergeWriteBlocker(cache=cache)
        await cache.set(MERGE_PROTECTED_CACHE_KEY, "garbage-without-separator")
        await _checker(db, blocker).check(branch=default_branch_scope_class)

    # --- write block of the apply of a staged schema change ---

    async def test_apply_protection_blocks_only_its_branch_with_the_error_of_its_state(
        self, db: InfrahubDatabase
    ) -> None:
        cache = MemoryCache()
        apply_write_blocker = StagedApplyWriteBlocker(cache=cache)
        await apply_write_blocker.set(branch="applying-branch", state=StagedApplyProtectionState.APPLYING)
        await apply_write_blocker.set(branch="apply-failed-branch", state=StagedApplyProtectionState.APPLY_FAILED)
        checker = _checker(db, MergeWriteBlocker(cache=cache))

        with pytest.raises(StagedApplyInProgressError) as running:
            await checker.check(branch=Branch(name="applying-branch", status=BranchStatus.APPLYING))
        with pytest.raises(StagedApplyRecoveryRequiredError) as failed:
            await checker.check(branch=Branch(name="apply-failed-branch", status=BranchStatus.APPLY_FAILED))
        await checker.check(branch=Branch(name="open-branch", status=BranchStatus.OPEN))

        assert (running.value.message, failed.value.message) == (
            SCHEMA_CHANGE_STAGED_APPLY_RUNNING_BLOCK_ERROR.format(branch="applying-branch"),
            SCHEMA_CHANGE_STAGED_APPLY_FAILED_BLOCK_ERROR.format(branch="apply-failed-branch"),
        )

    @pytest.fixture
    async def persisted_apply_failed_branch(self, db: InfrahubDatabase) -> AsyncGenerator[Branch]:
        """A branch persisted in APPLY_FAILED; reset to OPEN on teardown so the class-shared db stays clean."""
        branch = Branch(
            name="status-checker-db-apply-failed",
            status=BranchStatus.APPLY_FAILED,
            branched_from=Timestamp().to_string(),
        )
        await branch.save(db=db)
        yield branch
        branch.status = BranchStatus.OPEN
        await branch.save(db=db)

    async def test_cache_unreachable_blocks_a_branch_whose_apply_failed_via_db(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, persisted_apply_failed_branch: Branch
    ) -> None:
        apply_write_blocker = StagedApplyWriteBlocker(cache=UnreachableCache())
        checker = BranchStatusChecker(
            db=db, merge_write_blocker=MergeWriteBlocker(cache=MemoryCache()), apply_write_blocker=apply_write_blocker
        )

        with pytest.raises(StagedApplyRecoveryRequiredError):
            await checker.check_applying_status(branch=persisted_apply_failed_branch)
        await checker.check_applying_status(branch=default_branch_scope_class)

    async def test_stored_status_check_reads_the_database_without_the_write_block(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch
    ) -> None:
        """The cache holds no write block, as after a cache flush, while the database keeps the status of the apply."""
        branch = Branch(
            name="status-checker-stored-apply-failed",
            status=BranchStatus.APPLY_FAILED,
            branched_from=Timestamp().to_string(),
        )
        await branch.save(db=db)
        checker = _checker(db)

        with pytest.raises(StagedApplyRecoveryRequiredError) as failed:
            await checker.check_stored_applying_status(branch_name=branch.name)
        await checker.check_stored_applying_status(branch_name=default_branch_scope_class.name)

        assert failed.value.message == SCHEMA_CHANGE_STAGED_APPLY_FAILED_BLOCK_ERROR.format(branch=branch.name)
