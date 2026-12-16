"""The staging reader refuses a branch that the database holds as merged or that a merge holds."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub.branch.status_checker import BranchStatusChecker
from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.merge.write_blocker import MergeProtectionState, MergeWriteBlocker
from infrahub.core.registry import registry
from infrahub.core.schema_change.factory import build_schema_candidate_builder
from infrahub.core.schema_change.staging.apply_write_blocker import StagedApplyWriteBlocker
from infrahub.core.schema_change.staging.candidate_reader import StoredBranchStagingCandidateReader
from infrahub.exceptions import BranchAlreadyMergedError, BranchStatusError, MergeInProgressError
from tests.adapters.cache import MemoryCache
from tests.component.core.schema_change.helpers import RegistrySchemaReader

if TYPE_CHECKING:
    from infrahub.database import InfrahubDatabase

MERGED_BRANCH = "merged-while-waiting"
MERGING_BRANCH = "merging-while-waiting"


@dataclass(frozen=True)
class BlockedBranchCase:
    name: str
    branch_name: str
    error: type[BranchStatusError]
    message: str


BLOCKED_BRANCH_CASES: list[BlockedBranchCase] = [
    BlockedBranchCase(
        name="merged-branch",
        branch_name=MERGED_BRANCH,
        error=BranchAlreadyMergedError,
        message=f"Branch '{MERGED_BRANCH}' has been merged and is read-only. No modifications are allowed.",
    ),
    BlockedBranchCase(
        name="branch-of-a-running-merge",
        branch_name=MERGING_BRANCH,
        error=MergeInProgressError,
        message=f"Branch '{MERGING_BRANCH}' is being merged and is read-only. No modifications are allowed.",
    ),
]


class TestStagingReaderRefusesABlockedBranch:
    """Each branch stopped accepting writes in the database only, as when its status changes while a staging waits."""

    @pytest.fixture(scope="class")
    async def merge_write_blocker(self, db: InfrahubDatabase, default_branch_scope_class: Branch) -> MergeWriteBlocker:
        await Branch(name=MERGED_BRANCH, status=BranchStatus.MERGED).save(db=db)
        await Branch(name=MERGING_BRANCH).save(db=db)
        blocker = MergeWriteBlocker(cache=MemoryCache())
        await blocker.set(branch=MERGING_BRANCH, state=MergeProtectionState.MERGING)
        return blocker

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in BLOCKED_BRANCH_CASES])
    async def test_read_of_the_branch_is_refused(
        self, db: InfrahubDatabase, merge_write_blocker: MergeWriteBlocker, case: BlockedBranchCase
    ) -> None:
        reader = StoredBranchStagingCandidateReader(
            db=db,
            candidate_builder=build_schema_candidate_builder(),
            schema_reader=RegistrySchemaReader(),
            branch_status_checker=BranchStatusChecker(
                db=db,
                merge_write_blocker=merge_write_blocker,
                apply_write_blocker=StagedApplyWriteBlocker(cache=merge_write_blocker.cache),
            ),
            default_branch_name=registry.default_branch,
        )

        with pytest.raises(case.error, match=rf"^{re.escape(case.message)}$"):
            await reader.read_branch(branch_name=case.branch_name)
