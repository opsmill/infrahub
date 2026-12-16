from __future__ import annotations

import pytest
from neo4j.exceptions import TransientError

from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.schema_change.staging.apply_branch_status import StoredStagedApplyBranchStatusWriter
from infrahub.core.schema_change.staging.apply_write_blocker import StagedApplyWriteBlocker
from infrahub.database import InfrahubDatabaseMode
from tests.adapters.cache import MemoryCache
from tests.unit.core.schema_change.helpers import TRANSIENT_ERROR, TransientFailingDatabase

BRANCH_NAME = "add-serial"
BRANCH_ID = "4:5d2c1b0e-7a3f-4e61-9c8d-2b1a0f9e8d7c:12"
BRANCH_UUID = "18a2cd5c-3f0b-4c41-9d3e-6a1d7c2b9e10"
UPDATE_QUERY_NAME = "standard_node_update"


def _stored_branch() -> Branch:
    return Branch(name=BRANCH_NAME, id=BRANCH_ID, uuid=BRANCH_UUID, status=BranchStatus.APPLYING)


@pytest.mark.usefixtures("fast_record_write_retries")
async def test_a_status_save_outside_a_transaction_runs_again_after_a_transient_error() -> None:
    db = TransientFailingDatabase(failing_query_name=UPDATE_QUERY_NAME, nbr_failures=1)
    writer = StoredStagedApplyBranchStatusWriter(db=db, write_blocker=StagedApplyWriteBlocker(cache=MemoryCache()))
    branch = _stored_branch()

    await writer.mark_apply_failed(branch=branch)

    assert (branch.status, db.write_names) == (BranchStatus.APPLY_FAILED, [UPDATE_QUERY_NAME, UPDATE_QUERY_NAME])


@pytest.mark.usefixtures("fast_record_write_retries")
async def test_a_status_save_in_a_transaction_raises_a_transient_error_without_running_again() -> None:
    db = TransientFailingDatabase(
        failing_query_name=UPDATE_QUERY_NAME, nbr_failures=1, mode=InfrahubDatabaseMode.TRANSACTION
    )
    writer = StoredStagedApplyBranchStatusWriter(db=db, write_blocker=StagedApplyWriteBlocker(cache=MemoryCache()))

    with pytest.raises(TransientError, match=rf"^{TRANSIENT_ERROR}$"):
        await writer.reopen(branch=_stored_branch(), status=BranchStatus.OPEN)

    assert db.write_names == [UPDATE_QUERY_NAME]
