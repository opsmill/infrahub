from __future__ import annotations

import re
from dataclasses import dataclass

import pytest

from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.rebase.gate import STOPPED_REBASE_STATES, RebaseGate
from infrahub.core.schema_change.staging.apply_state import StagedApplyState
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import BranchNeedsRebaseError, MergeRefusedError, ValidationError
from tests.unit.core.schema_change.staging.helpers import ApplyStateReadCall, FixedApplyStateReader, SteppingClock

BRANCH_NAME = "device-serials"
REBASE_STARTED_AT = "2026-03-02T09:00:00.000000Z"
REQUEST_AT = Timestamp("2026-03-02T09:10:00.000000Z")

RUNNING_REBASE_REFUSAL = f"A rebase of branch '{BRANCH_NAME}' is running. Wait until the rebase task ends, then retry."
STOPPED_REBASE_REFUSAL = (
    f"A rebase of branch '{BRANCH_NAME}' stopped before it ended. The next rebase of the branch ends the stopped "
    "rebase, and so does the merge watcher task, which runs each minute. Then retry."
)
MERGE_REFUSAL = (
    f"A rebase of branch '{BRANCH_NAME}' is running, or it stopped and Infrahub has not ended it yet. "
    "Request the merge again once the rebase has ended."
)
WRITE_REFUSAL = (
    f"A rebase of branch '{BRANCH_NAME}' is running, or it stopped and Infrahub has not ended it yet. "
    "Send the request again once the rebase has ended."
)
READ_OF_THE_STATE = ApplyStateReadCall(
    branch=BRANCH_NAME, operation_started_at=Timestamp(REBASE_STARTED_AT), now=REQUEST_AT
)


@dataclass
class Gate:
    """A gate built on a reader that returns one state, with the branch of the request."""

    gate: RebaseGate
    branch: Branch
    state_reader: FixedApplyStateReader


def build_branch(*, rebase_started_at: str | None) -> Branch:
    return Branch(
        name=BRANCH_NAME,
        status=BranchStatus.OPEN if rebase_started_at is None else BranchStatus.NEED_REBASE,
        rebase_started_at=rebase_started_at,
    )


def build_gate(*, state: StagedApplyState, rebase_started_at: str | None) -> Gate:
    """Build a gate whose reader returns `state`, and a branch that holds `rebase_started_at`."""
    state_reader = FixedApplyStateReader(state=state)
    return Gate(
        gate=RebaseGate(state_reader=state_reader, clock=SteppingClock(start=REQUEST_AT, step_seconds=1)),
        branch=build_branch(rebase_started_at=rebase_started_at),
        state_reader=state_reader,
    )


@dataclass(frozen=True)
class StateCase:
    name: str
    state: StagedApplyState
    rebase_started_at: str | None


STATE_CASES = [
    StateCase(name="no_rebase", state=StagedApplyState.NONE, rebase_started_at=None),
    StateCase(name="running", state=StagedApplyState.RUNNING, rebase_started_at=REBASE_STARTED_AT),
    StateCase(name="stopped", state=StagedApplyState.STOPPED, rebase_started_at=REBASE_STARTED_AT),
    StateCase(
        name="stopped_without_lock", state=StagedApplyState.STOPPED_WITHOUT_LOCK, rebase_started_at=REBASE_STARTED_AT
    ),
]
STOPPED_REBASE_CASES = [case for case in STATE_CASES if case.state in STOPPED_REBASE_STATES]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in STATE_CASES])
async def test_read_state_returns_what_the_reader_tells_for_the_start_time_of_the_branch(case: StateCase) -> None:
    gate = build_gate(state=case.state, rebase_started_at=case.rebase_started_at)

    state = await gate.gate.read_state(branch=gate.branch)

    assert state is case.state
    assert gate.state_reader.calls == [
        ApplyStateReadCall(
            branch=BRANCH_NAME,
            operation_started_at=None if case.rebase_started_at is None else Timestamp(case.rebase_started_at),
            now=REQUEST_AT,
        )
    ]


async def test_refuse_rebase_refuses_a_branch_whose_rebase_runs() -> None:
    gate = build_gate(state=StagedApplyState.RUNNING, rebase_started_at=REBASE_STARTED_AT)

    with pytest.raises(ValidationError, match=f"^{re.escape(RUNNING_REBASE_REFUSAL)}$"):
        await gate.gate.refuse_rebase(branch=gate.branch)

    assert gate.state_reader.calls == [READ_OF_THE_STATE]


@pytest.mark.parametrize(
    "case", [pytest.param(case, id=case.name) for case in STATE_CASES if case.state is not StagedApplyState.RUNNING]
)
async def test_refuse_rebase_accepts_a_branch_whose_rebase_does_not_run(case: StateCase) -> None:
    gate = build_gate(state=case.state, rebase_started_at=case.rebase_started_at)

    await gate.gate.refuse_rebase(branch=gate.branch)


async def test_refuse_deletion_refuses_a_branch_whose_rebase_runs() -> None:
    gate = build_gate(state=StagedApplyState.RUNNING, rebase_started_at=REBASE_STARTED_AT)

    with pytest.raises(ValidationError, match=f"^{re.escape(RUNNING_REBASE_REFUSAL)}$"):
        await gate.gate.refuse_deletion(branch=gate.branch)

    assert gate.state_reader.calls == [READ_OF_THE_STATE]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in STOPPED_REBASE_CASES])
async def test_refuse_deletion_refuses_a_branch_whose_rebase_stopped_and_says_what_ends_it(case: StateCase) -> None:
    gate = build_gate(state=case.state, rebase_started_at=case.rebase_started_at)

    with pytest.raises(ValidationError, match=f"^{re.escape(STOPPED_REBASE_REFUSAL)}$"):
        await gate.gate.refuse_deletion(branch=gate.branch)

    assert gate.state_reader.calls == [READ_OF_THE_STATE]


async def test_refuse_deletion_accepts_a_branch_that_holds_no_start_time() -> None:
    gate = build_gate(state=StagedApplyState.NONE, rebase_started_at=None)

    await gate.gate.refuse_deletion(branch=gate.branch)


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in STOPPED_REBASE_CASES])
async def test_refuse_deletion_accepts_a_branch_in_deletion_whose_rebase_stopped(case: StateCase) -> None:
    gate = build_gate(state=case.state, rebase_started_at=case.rebase_started_at)
    gate.branch.status = BranchStatus.DELETING

    await gate.gate.refuse_deletion(branch=gate.branch)

    assert gate.state_reader.calls == [READ_OF_THE_STATE]


async def test_refuse_deletion_refuses_a_branch_in_deletion_whose_rebase_runs() -> None:
    gate = build_gate(state=StagedApplyState.RUNNING, rebase_started_at=REBASE_STARTED_AT)
    gate.branch.status = BranchStatus.DELETING

    with pytest.raises(ValidationError, match=f"^{re.escape(RUNNING_REBASE_REFUSAL)}$"):
        await gate.gate.refuse_deletion(branch=gate.branch)


def test_refuse_deletion_under_rebase_lock_refuses_a_branch_that_holds_a_start_time_and_says_what_ends_its_rebase() -> (
    None
):
    with pytest.raises(ValidationError, match=f"^{re.escape(STOPPED_REBASE_REFUSAL)}$"):
        RebaseGate.refuse_deletion_under_rebase_lock(branch=build_branch(rebase_started_at=REBASE_STARTED_AT))


def test_refuse_deletion_under_rebase_lock_accepts_a_branch_in_deletion_that_holds_a_start_time() -> None:
    branch = build_branch(rebase_started_at=REBASE_STARTED_AT)
    branch.status = BranchStatus.DELETING

    RebaseGate.refuse_deletion_under_rebase_lock(branch=branch)


def test_refuse_deletion_under_rebase_lock_accepts_a_branch_that_holds_no_start_time() -> None:
    RebaseGate.refuse_deletion_under_rebase_lock(branch=build_branch(rebase_started_at=None))


def test_refuse_merge_request_refuses_a_branch_that_holds_a_start_time() -> None:
    with pytest.raises(ValidationError, match=f"^{re.escape(MERGE_REFUSAL)}$") as refusal:
        RebaseGate.refuse_merge_request(branch=build_branch(rebase_started_at=REBASE_STARTED_AT))

    assert type(refusal.value) is ValidationError


def test_refuse_merge_refuses_a_branch_that_holds_a_start_time() -> None:
    with pytest.raises(MergeRefusedError, match=f"^{re.escape(MERGE_REFUSAL)}$"):
        RebaseGate.refuse_merge(branch=build_branch(rebase_started_at=REBASE_STARTED_AT))


def test_refuse_write_refuses_a_branch_that_holds_a_start_time() -> None:
    with pytest.raises(BranchNeedsRebaseError, match=f"^{re.escape(WRITE_REFUSAL)}$") as refusal:
        RebaseGate.refuse_write(branch=build_branch(rebase_started_at=REBASE_STARTED_AT))

    assert refusal.value.identifier == BRANCH_NAME


def test_refusals_of_a_merge_and_of_a_write_accept_a_branch_that_holds_no_start_time() -> None:
    branch = build_branch(rebase_started_at=None)

    RebaseGate.refuse_merge_request(branch=branch)
    RebaseGate.refuse_merge(branch=branch)
    RebaseGate.refuse_write(branch=branch)
