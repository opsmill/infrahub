from __future__ import annotations

from dataclasses import dataclass

import pytest

from infrahub.core.branch import Branch
from infrahub.core.diff.update_requester import BranchDiffUpdateRequester
from infrahub.core.timestamp import Timestamp

DIFF_MUST_END_AT_OR_AFTER = Timestamp("2026-03-02T09:10:00.000000Z")
BEFORE = Timestamp("2026-03-02T09:09:40.000000Z")
ALSO_BEFORE = Timestamp("2026-03-02T09:09:50.000000Z")
AFTER = Timestamp("2026-03-02T09:10:20.000000Z")
LATER = Timestamp("2026-03-02T09:10:40.000000Z")

BASE_BRANCH = Branch(name="main", is_default=True)
DIFF_BRANCH = Branch(name="device-serials")


@dataclass(frozen=True)
class EndTimedDiff:
    to_time: Timestamp


class ScriptedBranchDiffUpdater:
    """Returns one diff for each update, with the end times it was built with in their order; it calculates nothing."""

    def __init__(self, *, to_times: list[Timestamp]) -> None:
        self.to_times = to_times
        self.updates: list[tuple[Branch, Branch]] = []
        """The base branch and the diff branch of each update."""

    async def update_branch_diff(self, *, base_branch: Branch, diff_branch: Branch) -> EndTimedDiff:
        to_time = self.to_times[len(self.updates)]
        self.updates.append((base_branch, diff_branch))
        return EndTimedDiff(to_time=to_time)


@dataclass(frozen=True)
class RequestCase:
    name: str
    to_times: list[Timestamp]
    """The end time of the diff that each update of the diff would return."""

    nbr_updates: int
    returned_to_time: Timestamp


REQUEST_CASES = [
    RequestCase(name="first_diff_ends_after_the_time", to_times=[AFTER, LATER], nbr_updates=1, returned_to_time=AFTER),
    RequestCase(
        name="first_diff_ends_at_the_time",
        to_times=[DIFF_MUST_END_AT_OR_AFTER, LATER],
        nbr_updates=1,
        returned_to_time=DIFF_MUST_END_AT_OR_AFTER,
    ),
    RequestCase(
        name="first_diff_ends_before_the_time", to_times=[BEFORE, AFTER, LATER], nbr_updates=2, returned_to_time=AFTER
    ),
    RequestCase(
        name="second_diff_ends_before_the_time_too",
        to_times=[BEFORE, ALSO_BEFORE, LATER],
        nbr_updates=2,
        returned_to_time=ALSO_BEFORE,
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in REQUEST_CASES])
async def test_diff_that_ends_before_the_time_is_updated_once_more_and_the_last_diff_is_returned(
    case: RequestCase,
) -> None:
    diff_updater = ScriptedBranchDiffUpdater(to_times=case.to_times)
    requester = BranchDiffUpdateRequester(diff_coordinator=diff_updater)

    diff = await requester.request(
        base_branch=BASE_BRANCH, diff_branch=DIFF_BRANCH, ends_at_or_after=DIFF_MUST_END_AT_OR_AFTER
    )

    assert diff == EndTimedDiff(to_time=case.returned_to_time)
    assert diff_updater.updates == [(BASE_BRANCH, DIFF_BRANCH)] * case.nbr_updates
