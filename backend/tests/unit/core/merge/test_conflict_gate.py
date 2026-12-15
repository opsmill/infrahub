from __future__ import annotations

import re
from uuid import uuid4

import pytest

from infrahub.core.branch import Branch
from infrahub.core.constants import DiffAction
from infrahub.core.diff.model.path import BranchTrackingId, ConflictSelection, EnrichedDiffConflict
from infrahub.core.merge.conflict_gate import RefuseEveryConflictGate, RefuseUnresolvedConflictGate
from infrahub.exceptions import MergeConflictsUnresolvedError, MergeRefusedError
from tests.unit.core.schema_change.replay.helpers import DiffRequest, FakeBranchDiffReader

BRANCH_NAME = "feature"
HEIGHT_PATH = "data/17d2/height/value"
NAME_PATH = "data/17d3/name/value"
COLOR_PATH = "data/17d4/color/value"
EVERY_CONFLICT_REFUSAL = (
    "Branch feature contains conflicts with the default branch."
    " Please create a Proposed Change to resolve the conflicts or manually update them before merging."
)
BRANCH_DIFF_REQUEST = DiffRequest(diff_branch_name=BRANCH_NAME, tracking_id=BranchTrackingId(name=BRANCH_NAME))


def conflict(*, selected_branch: ConflictSelection | None, resolvable: bool = True) -> EnrichedDiffConflict:
    return EnrichedDiffConflict(
        uuid=str(uuid4()),
        base_branch_action=DiffAction.UPDATED,
        base_branch_value="180",
        diff_branch_action=DiffAction.UPDATED,
        diff_branch_value="190",
        selected_branch=selected_branch,
        resolvable=resolvable,
    )


@pytest.fixture
def source_branch() -> Branch:
    return Branch(name=BRANCH_NAME)


class TestRefuseEveryConflictGate:
    async def test_branch_without_a_conflict_passes(self, source_branch: Branch) -> None:
        diff_reader = FakeBranchDiffReader()

        await RefuseEveryConflictGate(diff_reader=diff_reader).check(source_branch=source_branch)

        assert diff_reader.conflict_requests == [BRANCH_DIFF_REQUEST]

    @pytest.mark.parametrize(
        "selected_branch",
        [
            pytest.param(None, id="conflict_with_no_selected_branch"),
            pytest.param(ConflictSelection.DIFF_BRANCH, id="conflict_resolved_for_the_branch"),
            pytest.param(ConflictSelection.BASE_BRANCH, id="conflict_resolved_for_the_default_branch"),
        ],
    )
    async def test_conflict_refuses_the_merge_whether_it_is_resolved_or_not(
        self, source_branch: Branch, selected_branch: ConflictSelection | None
    ) -> None:
        diff_reader = FakeBranchDiffReader(conflicts=[(HEIGHT_PATH, conflict(selected_branch=selected_branch))])

        with pytest.raises(MergeRefusedError, match=rf"^{re.escape(EVERY_CONFLICT_REFUSAL)}$"):
            await RefuseEveryConflictGate(diff_reader=diff_reader).check(source_branch=source_branch)

        assert diff_reader.conflict_requests == [BRANCH_DIFF_REQUEST]


class TestRefuseUnresolvedConflictGate:
    async def test_branch_without_a_conflict_passes(self, source_branch: Branch) -> None:
        diff_reader = FakeBranchDiffReader()

        await RefuseUnresolvedConflictGate(diff_reader=diff_reader).check(source_branch=source_branch)

        assert diff_reader.conflict_requests == [BRANCH_DIFF_REQUEST]

    async def test_conflicts_resolved_for_either_branch_pass(self, source_branch: Branch) -> None:
        diff_reader = FakeBranchDiffReader(
            conflicts=[
                (HEIGHT_PATH, conflict(selected_branch=ConflictSelection.DIFF_BRANCH)),
                (NAME_PATH, conflict(selected_branch=ConflictSelection.BASE_BRANCH)),
            ]
        )

        await RefuseUnresolvedConflictGate(diff_reader=diff_reader).check(source_branch=source_branch)

        assert diff_reader.conflict_requests == [BRANCH_DIFF_REQUEST]

    async def test_refusal_lists_each_conflict_with_no_selected_branch_or_that_cannot_be_resolved(
        self, source_branch: Branch
    ) -> None:
        diff_reader = FakeBranchDiffReader(
            conflicts=[
                (HEIGHT_PATH, conflict(selected_branch=None)),
                (NAME_PATH, conflict(selected_branch=ConflictSelection.DIFF_BRANCH)),
                (COLOR_PATH, conflict(selected_branch=ConflictSelection.DIFF_BRANCH, resolvable=False)),
            ]
        )

        with pytest.raises(
            MergeConflictsUnresolvedError,
            match=(
                r"^Unable to merge the branch 'feature', conflict resolution missing: "
                r"data/17d2/height/value, data/17d4/color/value$"
            ),
        ) as exc_info:
            await RefuseUnresolvedConflictGate(diff_reader=diff_reader).check(source_branch=source_branch)

        assert exc_info.value.conflict_paths == [HEIGHT_PATH, COLOR_PATH]
        assert exc_info.value.branch_name == BRANCH_NAME
