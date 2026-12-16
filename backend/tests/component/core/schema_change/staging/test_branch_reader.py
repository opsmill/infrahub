from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from infrahub.core.branch import Branch
from infrahub.core.schema_change.staging.branch_reader import StoredBranchReader
from infrahub.exceptions import BranchNotFoundError

if TYPE_CHECKING:
    from infrahub.database import InfrahubDatabase

BRANCH_NAME = "device-serials"
BRANCHED_FROM = "2026-03-01T08:00:00.000000Z"
REBASED_AT = "2026-03-05T08:00:00.000000Z"


async def test_branch_is_read_as_the_database_holds_it(db: InfrahubDatabase, default_branch: Branch) -> None:
    held_by_a_registry = Branch(name=BRANCH_NAME, branched_from=BRANCHED_FROM)
    await held_by_a_registry.save(db=db)
    stored = await Branch.get_by_name(db=db, name=BRANCH_NAME)
    stored.branched_from = REBASED_AT
    await stored.save(db=db)

    branch = await StoredBranchReader(db=db).get_branch(name=BRANCH_NAME)

    assert (branch.name, branch.branched_from) == (BRANCH_NAME, REBASED_AT)
    assert held_by_a_registry.branched_from == BRANCHED_FROM


async def test_branch_that_the_database_does_not_hold_is_not_found(
    db: InfrahubDatabase, default_branch: Branch
) -> None:
    with pytest.raises(BranchNotFoundError, match=rf"^Branch: {BRANCH_NAME} not found\.$"):
        await StoredBranchReader(db=db).get_branch(name=BRANCH_NAME)
