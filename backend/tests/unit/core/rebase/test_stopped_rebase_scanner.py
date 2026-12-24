from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING

from infrahub.core.query.branch import BranchGetRebaseStartedQueryResult
from infrahub.core.rebase.gate import RebaseGate
from infrahub.core.rebase.stopped_rebase_scanner import StoppedRebaseScanner
from infrahub.core.schema_change.staging.apply_state import StagedApplyState
from infrahub.core.timestamp import Timestamp
from infrahub.workflows.catalogue import BRANCH_REBASE_END_STOPPED
from tests.adapters.workflow import WorkflowRecorder
from tests.unit.core.rebase.helpers import CallLog, RecordingRebaseStateStore, StateOfEachBranchReader
from tests.unit.core.schema_change.staging.helpers import ApplyStateReadCall, SteppingClock

if TYPE_CHECKING:
    import pytest

LOGGER_NAME = "tests.stopped_rebase_scanner"
SCAN_AT = Timestamp("2026-03-02T09:10:00.000000Z")


@dataclass(frozen=True)
class StartedRebase:
    """A branch that holds the start time of a rebase, with the state that the reader returns for it."""

    branch_name: str
    started_at: str
    state: StagedApplyState


STARTED_REBASES = [
    StartedRebase(
        branch_name="device-serials", started_at="2026-03-02T09:00:00.000000Z", state=StagedApplyState.RUNNING
    ),
    StartedRebase(branch_name="rack-heights", started_at="2026-03-02T09:01:00.000000Z", state=StagedApplyState.STOPPED),
    StartedRebase(
        branch_name="site-codes",
        started_at="2026-03-02T09:02:00.000000Z",
        state=StagedApplyState.STOPPED_WITHOUT_LOCK,
    ),
]


async def test_scan_submits_one_task_for_each_stopped_rebase_and_none_for_a_running_rebase(
    caplog: pytest.LogCaptureFixture,
) -> None:
    state_reader = StateOfEachBranchReader(
        states={started_rebase.branch_name: started_rebase.state for started_rebase in STARTED_REBASES}
    )
    workflow = WorkflowRecorder()
    scanner = StoppedRebaseScanner(
        state_store=RecordingRebaseStateStore(
            calls=CallLog(),
            started_rebases=[
                BranchGetRebaseStartedQueryResult(
                    name=started_rebase.branch_name, rebase_started_at=Timestamp(started_rebase.started_at)
                )
                for started_rebase in STARTED_REBASES
            ],
        ),
        rebase_gate=RebaseGate(state_reader=state_reader, clock=SteppingClock(start=SCAN_AT, step_seconds=0)),
        workflow=workflow,
        log=logging.getLogger(LOGGER_NAME),
    )

    with caplog.at_level(logging.WARNING, logger=LOGGER_NAME):
        await scanner.scan()

    assert state_reader.calls == [
        ApplyStateReadCall(
            branch="device-serials", operation_started_at=Timestamp("2026-03-02T09:00:00.000000Z"), now=SCAN_AT
        ),
        ApplyStateReadCall(
            branch="rack-heights", operation_started_at=Timestamp("2026-03-02T09:01:00.000000Z"), now=SCAN_AT
        ),
        ApplyStateReadCall(
            branch="site-codes", operation_started_at=Timestamp("2026-03-02T09:02:00.000000Z"), now=SCAN_AT
        ),
    ]
    assert workflow.calls == [
        {
            "kind": "submit",
            "workflow": BRANCH_REBASE_END_STOPPED,
            "parameters": {"branch": "rack-heights"},
            "tags": ["infrahub.app/branch/rack-heights"],
        },
        {
            "kind": "submit",
            "workflow": BRANCH_REBASE_END_STOPPED,
            "parameters": {"branch": "site-codes"},
            "tags": ["infrahub.app/branch/site-codes"],
        },
    ]
    assert [record.getMessage() for record in caplog.records if record.name == LOGGER_NAME] == [
        "The rebase of branch 'rack-heights' that started at 2026-03-02T09:01:00.000000Z stopped before it ended; "
        "submitting the task that ends it",
        "The rebase of branch 'site-codes' that started at 2026-03-02T09:02:00.000000Z stopped before it ended; "
        "submitting the task that ends it",
    ]
