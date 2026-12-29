from __future__ import annotations

import asyncio
from dataclasses import dataclass, replace

import pytest
from neo4j.exceptions import ConnectionAcquisitionTimeoutError, ServiceUnavailable, SessionExpired
from structlog.testing import capture_logs

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.context import InfrahubContext
from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.schema_change.before_merge.models import RequestedCalculation
from infrahub.core.schema_change.before_merge.requester import BeforeMergeResultRequester
from infrahub.core.schema_change.before_merge.state_reader import BeforeMergeCalculationState
from infrahub.core.schema_change.enums import SchemaChangeImpactStatus
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import BranchNotFoundError, ValidationError, WorkflowOrchestrationError
from infrahub.workflows.catalogue import SCHEMA_CHANGE_BEFORE_MERGE_RESULT_CALCULATE
from tests.adapters.workflow import ContextRecordingWorkflow, HeldSubmissionWorkflow
from tests.unit.core.schema_change.staging.helpers import HELD_CALL_WAIT_SECONDS, FixedBranchReader

from .helpers import FixedProposedChangeSource, RequestRecorder, waiting_calculation

REQUEST_TIME = Timestamp("2026-03-02T09:10:00Z")
WAITING = replace(waiting_calculation(at=REQUEST_TIME), task_id="calculation-task")
CONTEXT = InfrahubContext.init(
    branch=Branch(name="main", is_default=True), account=AccountSession(account_id="reviewer", auth_type=AuthType.API)
)


def build_requester(
    *,
    branch: Branch | None,
    recorder: RequestRecorder,
    workflow: ContextRecordingWorkflow,
    proposed_changes: FixedProposedChangeSource | None = None,
) -> BeforeMergeResultRequester:
    return BeforeMergeResultRequester(
        branch_reader=FixedBranchReader(
            branches=[branch] if branch is not None else [],
            journal=[],
            error=BranchNotFoundError(identifier="missing") if branch is None else None,
        ),
        merge_task_finder=recorder,
        state_reader=recorder,
        repository=recorder,
        proposed_change_source=proposed_changes or FixedProposedChangeSource(ids=[]),
        workflow=workflow,
        context=CONTEXT,
        clock=lambda: REQUEST_TIME,
    )


@pytest.mark.parametrize(
    ("branch", "error"),
    [
        (Branch(name="production", is_default=True), r"^The default branch has no before-merge result\.$"),
        (None, r"^Branch: missing not found\.$"),
    ],
    ids=["default", "missing"],
)
async def test_refuses_a_default_or_missing_branch_without_writing(branch: Branch | None, error: str) -> None:
    recorder = RequestRecorder()
    workflow = ContextRecordingWorkflow()
    requester = build_requester(branch=branch, recorder=recorder, workflow=workflow)

    with pytest.raises(ValidationError, match=error):
        await requester.request(branch_name=branch.name if branch is not None else "missing", user_id="reviewer")

    assert recorder.writes == []
    assert workflow.submit_calls == []


@pytest.mark.parametrize("merge_task_id", ["merge-task", None])
async def test_merge_takes_precedence_over_a_running_calculation(merge_task_id: str | None) -> None:
    recorder = RequestRecorder(record=WAITING, state=BeforeMergeCalculationState.RUNNING, merge_task_id=merge_task_id)
    workflow = ContextRecordingWorkflow()
    requester = build_requester(
        branch=Branch(name="feature", status=BranchStatus.MERGING), recorder=recorder, workflow=workflow
    )

    result = await requester.request(branch_name="feature", user_id="reviewer")

    assert result == RequestedCalculation(started=False, task_id=merge_task_id)
    assert recorder.merge_branches == ["feature"]
    assert recorder.writes == []
    assert workflow.submit_calls == []


@pytest.mark.parametrize("status", [BranchStatus.MERGED, BranchStatus.MERGE_FAILED, BranchStatus.DELETING])
async def test_refuses_to_replace_a_result_on_an_unavailable_branch(status: BranchStatus) -> None:
    recorder = RequestRecorder()
    workflow = ContextRecordingWorkflow()
    requester = build_requester(branch=Branch(name="feature", status=status), recorder=recorder, workflow=workflow)

    with pytest.raises(
        ValidationError, match=rf"^Cannot run pre-merge schema checks on a branch with status {status.value}\.$"
    ):
        await requester.request(branch_name="feature", user_id="reviewer")

    assert recorder.writes == []
    assert workflow.submit_calls == []


@pytest.mark.parametrize("status", [BranchStatus.NEED_REBASE, BranchStatus.NEED_UPGRADE_REBASE])
async def test_can_request_checks_before_rebasing(status: BranchStatus) -> None:
    workflow = ContextRecordingWorkflow()
    requester = build_requester(
        branch=Branch(name="feature", status=status), recorder=RequestRecorder(), workflow=workflow
    )

    result = await requester.request(branch_name="feature", user_id="reviewer")

    (task_id,) = workflow.task_ids
    assert result == RequestedCalculation(started=True, task_id=task_id)


@pytest.mark.parametrize("state", [BeforeMergeCalculationState.WAITING, BeforeMergeCalculationState.RUNNING])
@pytest.mark.parametrize("task_id", ["calculation-task", None])
async def test_reuses_a_waiting_or_running_calculation_even_while_submission_is_pending(
    task_id: str | None, state: BeforeMergeCalculationState
) -> None:
    recorder = RequestRecorder(record=replace(WAITING, task_id=task_id), state=state)
    workflow = ContextRecordingWorkflow()
    requester = build_requester(branch=Branch(name="feature"), recorder=recorder, workflow=workflow)

    result = await requester.request(branch_name="feature", user_id="reviewer")

    assert result == RequestedCalculation(started=False, task_id=task_id)
    assert recorder.writes == []
    assert workflow.submit_calls == []


@pytest.mark.parametrize(
    "state",
    [
        None,
        BeforeMergeCalculationState.DONE,
        BeforeMergeCalculationState.FAILED,
        BeforeMergeCalculationState.NOT_STARTED,
        BeforeMergeCalculationState.STOPPED,
    ],
)
async def test_starts_a_calculation_when_none_runs(state: BeforeMergeCalculationState | None) -> None:
    record = WAITING if state is not None else None
    if state is BeforeMergeCalculationState.DONE:
        record = replace(
            WAITING,
            status=SchemaChangeImpactStatus.DONE,
            stage=None,
            branched_from=REQUEST_TIME.to_string(),
            schema_hash="branch",
            default_branch_schema_hash="main",
        )
    elif state is BeforeMergeCalculationState.FAILED:
        record = replace(WAITING, status=SchemaChangeImpactStatus.FAILED, error="Failed")
    recorder = RequestRecorder(record=record, state=state)
    workflow = ContextRecordingWorkflow()
    requester = build_requester(branch=Branch(name="feature"), recorder=recorder, workflow=workflow)

    result = await requester.request(branch_name="feature", user_id="reviewer")

    (task_id,) = workflow.task_ids
    assert result == RequestedCalculation(started=True, task_id=task_id)
    assert recorder.writes == [
        ("start", "feature", REQUEST_TIME.to_string(), "reviewer"),
        ("set_task", "new-impact", task_id),
    ]
    assert workflow.contexts == [CONTEXT]
    assert workflow.submit_calls == [
        {
            "kind": "submit",
            "workflow": SCHEMA_CHANGE_BEFORE_MERGE_RESULT_CALCULATE,
            "parameters": {"branch_name": "feature", "impact_id": "new-impact"},
            "tags": ["infrahub.app/branch/feature"],
        }
    ]


async def test_calculation_is_related_to_each_open_proposed_change_of_the_branch_when_it_is_submitted() -> None:
    recorder = RequestRecorder()
    workflow = ContextRecordingWorkflow()
    proposed_changes = FixedProposedChangeSource(ids=["proposed-change-1", "proposed-change-2"])
    requester = build_requester(
        branch=Branch(name="feature"), recorder=recorder, workflow=workflow, proposed_changes=proposed_changes
    )

    await requester.request(branch_name="feature", user_id="reviewer")

    assert proposed_changes.lookups == ["feature"]
    (submission,) = workflow.submit_calls
    assert submission["tags"] == [
        "infrahub.app/branch/feature",
        "infrahub.app/node/proposed-change-1",
        "infrahub.app/node/proposed-change-2",
    ]


async def test_proposed_changes_that_cannot_be_read_leave_no_calculation_reserved() -> None:
    recorder = RequestRecorder()
    workflow = ContextRecordingWorkflow()
    requester = build_requester(
        branch=Branch(name="feature"),
        recorder=recorder,
        workflow=workflow,
        proposed_changes=FixedProposedChangeSource(ids=[], error=ServiceUnavailable("database unavailable")),
    )

    with pytest.raises(ServiceUnavailable, match=r"^database unavailable$"):
        await requester.request(branch_name="feature", user_id="reviewer")

    assert recorder.writes == []
    assert workflow.submit_calls == []


@pytest.mark.parametrize("task_id", ["winning-task", None])
async def test_lost_reservation_returns_the_winning_task_without_submitting(task_id: str | None) -> None:
    recorder = RequestRecorder(
        record=replace(WAITING, status=SchemaChangeImpactStatus.FAILED, stage=None, error="Failed"),
        state=BeforeMergeCalculationState.FAILED,
        concurrent_result=replace(WAITING, uuid="winner", task_id=task_id),
    )
    workflow = ContextRecordingWorkflow()
    requester = build_requester(branch=Branch(name="feature"), recorder=recorder, workflow=workflow)

    result = await requester.request(branch_name="feature", user_id="reviewer")

    assert result == RequestedCalculation(started=False, task_id=task_id)
    assert recorder.writes == []
    assert workflow.submit_calls == []


@dataclass(frozen=True)
class TaskWriteErrorCase:
    name: str
    error: Exception


TASK_WRITE_ERRORS: list[TaskWriteErrorCase] = [
    TaskWriteErrorCase(name="session_expired", error=SessionExpired("Session expired")),
    TaskWriteErrorCase(name="pool_timeout", error=ConnectionAcquisitionTimeoutError("Pool exhausted")),
    TaskWriteErrorCase(name="service_unavailable", error=ServiceUnavailable("Service unavailable")),
]


@pytest.mark.parametrize("case", TASK_WRITE_ERRORS, ids=lambda case: case.name)
async def test_returns_the_submitted_task_when_recording_its_id_fails(case: TaskWriteErrorCase) -> None:
    recorder = RequestRecorder()
    recorder.set_task_error = case.error
    workflow = ContextRecordingWorkflow()
    requester = build_requester(branch=Branch(name="feature"), recorder=recorder, workflow=workflow)

    with capture_logs() as logs:
        result = await requester.request(branch_name="feature", user_id="reviewer")

    (task_id,) = workflow.task_ids
    assert result == RequestedCalculation(started=True, task_id=task_id)
    assert [(entry["event"], entry["task_id"], entry["exc_info"]) for entry in logs] == [
        ("schema_change_before_merge_task_not_recorded", task_id, True)
    ]
    assert recorder.writes == [
        ("start", "feature", REQUEST_TIME.to_string(), "reviewer"),
        ("set_task", "new-impact", task_id),
    ]


async def test_submission_error_fails_the_new_record_without_exposing_internal_details() -> None:
    recorder = RequestRecorder()
    workflow = ContextRecordingWorkflow()
    failure = RuntimeError("Internal submission details")
    workflow.failures.append(failure)
    requester = build_requester(branch=Branch(name="feature"), recorder=recorder, workflow=workflow)

    with pytest.raises(WorkflowOrchestrationError, match=r"^The calculation could not be started\.$") as raised:
        await requester.request(branch_name="feature", user_id="reviewer")

    assert raised.value.__cause__ is failure
    assert recorder.writes == [
        ("start", "feature", REQUEST_TIME.to_string(), "reviewer"),
        ("fail", "new-impact", "The calculation could not be started."),
    ]


async def test_preserves_the_submission_error_when_recording_the_failure_times_out() -> None:
    recorder = RequestRecorder()
    recorder.fail_error = ConnectionAcquisitionTimeoutError("Pool exhausted")
    workflow = ContextRecordingWorkflow()
    failure = RuntimeError("Internal submission details")
    workflow.failures.append(failure)
    requester = build_requester(branch=Branch(name="feature"), recorder=recorder, workflow=workflow)

    with (
        capture_logs() as logs,
        pytest.raises(WorkflowOrchestrationError, match=r"^The calculation could not be started\.$") as raised,
    ):
        await requester.request(branch_name="feature", user_id="reviewer")

    assert raised.value.__cause__ is failure
    assert [(entry["event"], entry["impact_id"], entry["exc_info"]) for entry in logs] == [
        ("schema_change_before_merge_not_submitted", "new-impact", True),
        ("schema_change_before_merge_not_failed", "new-impact", True),
    ]


async def test_cancellation_during_submission_still_records_the_task() -> None:
    recorder = RequestRecorder()
    workflow = HeldSubmissionWorkflow()
    requester = build_requester(branch=Branch(name="feature"), recorder=recorder, workflow=workflow)
    request = asyncio.create_task(requester.request(branch_name="feature", user_id="reviewer"))
    await asyncio.wait_for(workflow.waiting.wait(), timeout=HELD_CALL_WAIT_SECONDS)

    request.cancel()
    workflow.release.set()
    with pytest.raises(asyncio.CancelledError):
        await request

    (task_id,) = workflow.task_ids
    assert recorder.writes == [
        ("start", "feature", REQUEST_TIME.to_string(), "reviewer"),
        ("set_task", "new-impact", task_id),
    ]
