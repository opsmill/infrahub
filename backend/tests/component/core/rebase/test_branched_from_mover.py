from __future__ import annotations

import logging
import re
from typing import TYPE_CHECKING

import pytest

from infrahub.core.branch import Branch
from infrahub.core.constants import SYSTEM_USER_ID
from infrahub.core.initialization import create_branch
from infrahub.core.rebase.branched_from_mover import BeforeMoveReading, BranchedFromMover
from infrahub.core.rebase.state_store import RebaseBranchStateStore
from infrahub.core.registry import registry
from infrahub.core.timestamp import Timestamp
from tests.component.core.rebase.helpers import USER_ID

if TYPE_CHECKING:
    from infrahub.core.diff.merger.exclusion_plan import OwnerDiffResolution
    from infrahub.database import InfrahubDatabase


class NoOwnerListResolutionReader:
    """Returns no resolution for every branch; it reads no diff."""

    async def read(self, *, branch: Branch) -> list[OwnerDiffResolution]:
        return []


async def test_move_changes_nothing_once_another_worker_ended_the_rebase(
    db: InfrahubDatabase, default_branch: Branch
) -> None:
    branch = await create_branch(branch_name="ended-before-the-move", db=db)
    state_store = RebaseBranchStateStore(db=db, branch_registry=registry)
    started_at = Timestamp()
    await state_store.start(branch=branch, at=started_at)
    branch_of_the_other_worker = await Branch.get_by_name(name=branch.name, db=db)
    await state_store.restore(branch=branch_of_the_other_worker, user_id=SYSTEM_USER_ID)
    stored_before = await Branch.get_by_name(name=branch.name, db=db)
    mover = BranchedFromMover(
        db=db,
        default_branch=default_branch,
        owner_list_resolution_reader=NoOwnerListResolutionReader(),
        log=logging.getLogger(__name__),
    )

    with pytest.raises(
        ValueError,
        match=(
            rf"^Branch '{branch.name}' no longer holds the start time of the rebase that this write ends: "
            rf"{re.escape(started_at.to_string())}$"
        ),
    ):
        await mover.move(
            branch=branch,
            reading=BeforeMoveReading(owner_lists=[], node_uuids_to_check=[]),
            rebase_at=Timestamp(),
            user_id=USER_ID,
        )

    stored = await Branch.get_by_name(name=branch.name, db=db)
    assert stored.model_dump() == stored_before.model_dump()
