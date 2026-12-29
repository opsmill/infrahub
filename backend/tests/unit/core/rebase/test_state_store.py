from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING
from uuid import UUID

import pytest

from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.models import SchemaBranchHash
from infrahub.core.rebase.state_store import RebaseBranchStateStore
from infrahub.core.registry import Registry
from infrahub.core.timestamp import Timestamp
from tests.unit.core.schema_change.helpers import TransientFailingDatabase

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

BRANCHED_FROM = "2026-03-01T09:00:00.000000Z"
REBASE_STARTED_AT = "2026-03-02T09:00:00.000000Z"
USER_ID = "17a41f28-3bbd-4b6d-9b55-6f0c5d2a8e11"
SCHEMA_HASH = SchemaBranchHash(main="5f2c0d7e9a1b4c3d8e6f7a0b1c2d3e4f")


@dataclass(frozen=True)
class StateWriteCase:
    name: str
    query_name: str
    write: Callable[[RebaseBranchStateStore, Branch], Awaitable[None]]
    stored_status: BranchStatus
    stored_started_at: str | None
    decisions: dict[str, bool]
    """What the statement returns on its own decisions, next to the stored state."""


STATE_WRITE_CASES = [
    StateWriteCase(
        name="start",
        query_name="rebase-state-start",
        write=lambda state_store, branch: state_store.start(branch=branch, at=Timestamp(REBASE_STARTED_AT)),
        stored_status=BranchStatus.NEED_REBASE,
        stored_started_at=REBASE_STARTED_AT,
        decisions={
            "has_earlier_start_time": False,
            "is_status_accepted": True,
            "is_at_later_than_branched_from": True,
        },
    ),
    StateWriteCase(
        name="restore",
        query_name="rebase-state-restore",
        write=lambda state_store, branch: state_store.restore(branch=branch, user_id=USER_ID),
        stored_status=BranchStatus.NEED_UPGRADE_REBASE,
        stored_started_at=None,
        decisions={"has_status_before_rebase": True, "holds_start_time": True},
    ),
    StateWriteCase(
        name="open",
        query_name="rebase-state-end",
        write=lambda state_store, branch: state_store.open(branch=branch, schema_hash=SCHEMA_HASH, user_id=USER_ID),
        stored_status=BranchStatus.OPEN,
        stored_started_at=None,
        decisions={"holds_start_time": True},
    ),
]


@pytest.mark.usefixtures("database_retries_without_wait")
@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in STATE_WRITE_CASES])
async def test_state_write_runs_again_after_a_transient_error(case: StateWriteCase) -> None:
    branch = Branch(
        name="device-serials", uuid=UUID("0b9e7c52-5a0f-4c1b-8d35-2f6c1e4a7d90"), branched_from=BRANCHED_FROM
    )
    db = TransientFailingDatabase(
        failing_query_name=case.query_name,
        nbr_failures=1,
        row={
            "status": case.stored_status.value,
            "status_before_rebase": None,
            "rebase_started_at": case.stored_started_at,
            "branched_from": BRANCHED_FROM,
            "schema_hash": SCHEMA_HASH.model_dump_json(),
            "schema_changed_at": None,
            "updated_at": REBASE_STARTED_AT,
            "updated_by": USER_ID,
            **case.decisions,
        },
    )

    await case.write(RebaseBranchStateStore(db=db, branch_registry=Registry()), branch)

    assert db.write_names == [case.query_name, case.query_name]
    assert branch.status == case.stored_status
    assert branch.rebase_started_at == case.stored_started_at
