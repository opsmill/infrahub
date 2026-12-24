from __future__ import annotations

import re
from typing import TYPE_CHECKING

import pytest

from infrahub.branch.status_checker import BranchStatusChecker
from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.merge.write_blocker import MergeWriteBlocker
from infrahub.exceptions import BranchNeedsRebaseError
from tests.adapters.cache import MemoryCache

if TYPE_CHECKING:
    from infrahub.database import InfrahubDatabase

REBASE_STARTED_AT = "2026-03-02T09:10:00.000000Z"
REBASE_NOT_ENDED = (
    "A rebase of branch 'rebase-branch' is running, or it stopped and Infrahub has not ended it yet. "
    "Send the request again once the rebase has ended."
)
REBASE_NEEDED = "Branch rebase-branch must be rebased before any updates can be made"


@pytest.fixture
def checker(unconnected_db: InfrahubDatabase) -> BranchStatusChecker:
    return BranchStatusChecker(db=unconnected_db, merge_write_blocker=MergeWriteBlocker(cache=MemoryCache()))


class TestCheckNeedsRebaseStatus:
    def test_branch_whose_rebase_has_not_ended_is_refused_with_the_request_to_send_the_write_again(
        self, checker: BranchStatusChecker
    ) -> None:
        branch = Branch(
            name="rebase-branch",
            status=BranchStatus.NEED_REBASE,
            rebase_started_at=REBASE_STARTED_AT,
            status_before_rebase=BranchStatus.OPEN,
        )

        with pytest.raises(BranchNeedsRebaseError, match=rf"^{re.escape(REBASE_NOT_ENDED)}$") as exc:
            checker.check_needs_rebase_status(branch=branch)

        assert exc.value.identifier == "rebase-branch"

    def test_branch_that_needs_a_rebase_and_has_none_started_is_refused_with_the_request_to_rebase_it(
        self, checker: BranchStatusChecker
    ) -> None:
        branch = Branch(name="rebase-branch", status=BranchStatus.NEED_REBASE)

        with pytest.raises(BranchNeedsRebaseError, match=rf"^{re.escape(REBASE_NEEDED)}$") as exc:
            checker.check_needs_rebase_status(branch=branch)

        assert exc.value.identifier == "rebase-branch"

    def test_open_branch_is_accepted(self, checker: BranchStatusChecker) -> None:
        checker.check_needs_rebase_status(branch=Branch(name="open-branch", status=BranchStatus.OPEN))
