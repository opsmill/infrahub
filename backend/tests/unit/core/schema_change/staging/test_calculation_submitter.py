from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.context import InfrahubContext
from infrahub.core.branch import Branch
from infrahub.core.schema_change.impact_repository import build_running_staged_impact
from infrahub.core.schema_change.staging.calculation_submitter import StagedImpactCalculationSubmitter
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import StagedImpactNotSubmittedError, UnsubmittedImpactState
from infrahub.workflows.catalogue import SCHEMA_CHANGE_STAGED_IMPACT_CALCULATE
from tests.adapters.workflow import ContextRecordingWorkflow, HeldSubmissionWorkflow
from tests.unit.core.schema_change.staging.helpers import (
    HELD_CALL_WAIT_SECONDS,
    HeldImpactReplacingStore,
    ImpactFailure,
    ImpactReplacement,
    ImpactReplacingStore,
    ImpactStoreErrors,
    RecordingImpactStore,
)

if TYPE_CHECKING:
    from infrahub.core.schema_change.models import SchemaChangeImpact
    from infrahub.workflows.models import WorkflowInfo

BRANCH_NAME = "device-serials"
BRANCH_TAG = "infrahub.app/branch/device-serials"
USER_ID = "a1b2c3d4-0000-4000-8000-000000000001"
SCHEMA_CHANGE_ID = "18a2cd60-2222-4a6b-9c3d-2e4f6a8b0c1d"
NOT_STARTED_ERROR = "The calculation could not be started."
NOT_STARTED_MESSAGE = (
    f"The calculation of the impact of the schema change staged on the branch '{BRANCH_NAME}' did not start, because "
    "the request to the task manager failed."
)
TASK_SERVER_ERROR = "The task server did not answer"
DATABASE_ERROR = "Unable to connect to the database at bolt://database:7687"


@dataclass
class Submission:
    """A submitter of the calculation of a running impact, with the doubles that it submits to and writes to."""

    submitter: StagedImpactCalculationSubmitter
    impact: SchemaChangeImpact
    store: RecordingImpactStore
    context: InfrahubContext

    async def run(self) -> WorkflowInfo:
        return await self.submitter.submit(branch_name=BRANCH_NAME, impact_id=self.impact.uuid, context=self.context)


def build_submission(
    workflow: ContextRecordingWorkflow, store_errors: ImpactStoreErrors | None = None, is_impact_held: bool = True
) -> Submission:
    """Build a submission of a running impact; without `is_impact_held`, the store no longer holds the impact."""
    impact = build_running_staged_impact(
        branch=BRANCH_NAME, at=Timestamp("2026-03-02T09:00:00.000000Z"), user_id=USER_ID
    )
    store = RecordingImpactStore(impact=impact if is_impact_held else None, journal=[], errors=store_errors)
    return Submission(
        submitter=StagedImpactCalculationSubmitter(workflow=workflow, impacts=store),
        impact=impact,
        store=store,
        context=InfrahubContext.init(
            branch=Branch(name=BRANCH_NAME),
            account=AccountSession(auth_type=AuthType.JWT, authenticated=True, account_id=USER_ID),
        ),
    )


async def test_submission_returns_the_task_of_the_calculation_of_the_impact_and_leaves_the_impact_running() -> None:
    workflow = ContextRecordingWorkflow()
    submission = build_submission(workflow=workflow)

    task = await submission.run()

    assert [str(task.id)] == workflow.task_ids
    assert [(call["workflow"], call["parameters"], call["tags"]) for call in workflow.submit_calls] == [
        (
            SCHEMA_CHANGE_STAGED_IMPACT_CALCULATE,
            {"branch_name": BRANCH_NAME, "impact_id": submission.impact.uuid},
            [BRANCH_TAG],
        )
    ]
    assert workflow.contexts == [submission.context]
    assert submission.store.failures == []


async def test_submission_that_raises_sets_the_impact_to_failed_and_raises_with_the_error_as_its_cause() -> None:
    workflow = ContextRecordingWorkflow()
    error = RuntimeError(TASK_SERVER_ERROR)
    workflow.failures.append(error)
    submission = build_submission(workflow=workflow)

    with pytest.raises(StagedImpactNotSubmittedError) as raised:
        await submission.run()

    assert raised.value.message == (
        f"{NOT_STARTED_MESSAGE} The impact is marked as failed. Recalculate the impact once the task manager is "
        "available again."
    )
    assert (raised.value.is_impact_left_running, raised.value.impact_id, raised.value.__cause__) == (
        False,
        submission.impact.uuid,
        error,
    )
    assert submission.store.failures == [ImpactFailure(impact_id=submission.impact.uuid, error=NOT_STARTED_ERROR)]
    assert workflow.submit_calls == []


async def test_submission_that_raises_tells_that_the_impact_was_replaced_when_it_is_no_longer_running() -> None:
    workflow = ContextRecordingWorkflow()
    error = RuntimeError(TASK_SERVER_ERROR)
    workflow.failures.append(error)
    submission = build_submission(workflow=workflow, is_impact_held=False)

    with pytest.raises(StagedImpactNotSubmittedError) as raised:
        await submission.run()

    assert raised.value.message == (
        f"{NOT_STARTED_MESSAGE} Another request replaced or discarded this impact while this request ran, so the "
        "staged schema change of the branch now has a newer impact, or none. Query the staged schema change of the "
        "branch to read its current impact."
    )
    assert (raised.value.is_impact_left_running, raised.value.__cause__) == (False, error)
    assert submission.store.failures == []


async def test_submission_that_raises_tells_that_the_impact_is_left_running_when_it_cannot_be_set_to_failed() -> None:
    workflow = ContextRecordingWorkflow()
    error = RuntimeError(TASK_SERVER_ERROR)
    workflow.failures.append(error)
    submission = build_submission(
        workflow=workflow, store_errors=ImpactStoreErrors(failure=ConnectionError(DATABASE_ERROR))
    )

    with pytest.raises(StagedImpactNotSubmittedError) as raised:
        await submission.run()

    assert raised.value.message == (
        f"{NOT_STARTED_MESSAGE} The impact could not be marked as failed, so it still shows as running although no "
        "calculation runs for it. Recalculate the impact to replace it."
    )
    assert (raised.value.is_impact_left_running, raised.value.__cause__) == (True, error)
    assert submission.store.failures == []


async def test_request_cancelled_during_the_submission_still_submits_the_calculation_then_is_cancelled() -> None:
    workflow = HeldSubmissionWorkflow()
    submission = build_submission(workflow=workflow)
    request = asyncio.create_task(submission.run())
    await asyncio.wait_for(workflow.waiting.wait(), timeout=HELD_CALL_WAIT_SECONDS)

    request.cancel()
    workflow.release.set()
    with pytest.raises(asyncio.CancelledError):
        await request

    assert [call["parameters"] for call in workflow.submit_calls] == [
        {"branch_name": BRANCH_NAME, "impact_id": submission.impact.uuid}
    ]
    assert submission.store.failures == []


async def test_request_cancelled_during_a_submission_that_raises_still_sets_the_impact_to_failed() -> None:
    workflow = HeldSubmissionWorkflow()
    workflow.failures.append(RuntimeError(TASK_SERVER_ERROR))
    submission = build_submission(workflow=workflow)
    request = asyncio.create_task(submission.run())
    await asyncio.wait_for(workflow.waiting.wait(), timeout=HELD_CALL_WAIT_SECONDS)

    request.cancel()
    workflow.release.set()
    with pytest.raises(asyncio.CancelledError):
        await request

    assert workflow.submit_calls == []
    assert submission.store.failures == [ImpactFailure(impact_id=submission.impact.uuid, error=NOT_STARTED_ERROR)]


async def test_recalculation_cancelled_while_the_impact_is_replaced_still_submits_the_calculation_then_is_cancelled() -> (
    None
):
    workflow = ContextRecordingWorkflow()
    submission = build_submission(workflow=workflow)
    store = HeldImpactReplacingStore(impact=submission.impact, journal=[])
    submitter = StagedImpactCalculationSubmitter(workflow=workflow, impacts=store)
    request = asyncio.create_task(
        submitter.recalculate(
            branch_name=BRANCH_NAME, schema_change_id=SCHEMA_CHANGE_ID, user_id=USER_ID, context=submission.context
        )
    )
    await asyncio.wait_for(store.waiting.wait(), timeout=HELD_CALL_WAIT_SECONDS)

    request.cancel()
    store.release.set()
    with pytest.raises(asyncio.CancelledError):
        await request

    assert store.replacements == [
        ImpactReplacement(branch=BRANCH_NAME, schema_change_id=SCHEMA_CHANGE_ID, user_id=USER_ID)
    ]
    assert [call["parameters"] for call in workflow.submit_calls] == [
        {"branch_name": BRANCH_NAME, "impact_id": submission.impact.uuid}
    ]
    assert store.failures == []


async def test_recalculation_replaces_the_impact_and_returns_the_task_of_its_calculation() -> None:
    workflow = ContextRecordingWorkflow()
    submission = build_submission(workflow=workflow)
    store = ImpactReplacingStore(impact=submission.impact, journal=[])
    submitter = StagedImpactCalculationSubmitter(workflow=workflow, impacts=store)

    task = await submitter.recalculate(
        branch_name=BRANCH_NAME, schema_change_id=SCHEMA_CHANGE_ID, user_id=USER_ID, context=submission.context
    )

    assert task is not None
    assert [str(task.id)] == workflow.task_ids
    assert store.replacements == [
        ImpactReplacement(branch=BRANCH_NAME, schema_change_id=SCHEMA_CHANGE_ID, user_id=USER_ID)
    ]
    assert [call["parameters"] for call in workflow.submit_calls] == [
        {"branch_name": BRANCH_NAME, "impact_id": submission.impact.uuid}
    ]


async def test_recalculation_of_a_schema_change_that_the_branch_does_not_hold_returns_none_and_submits_nothing() -> (
    None
):
    workflow = ContextRecordingWorkflow()
    submission = build_submission(workflow=workflow)
    store = ImpactReplacingStore(impact=None, journal=[])
    submitter = StagedImpactCalculationSubmitter(workflow=workflow, impacts=store)

    task = await submitter.recalculate(
        branch_name=BRANCH_NAME, schema_change_id=SCHEMA_CHANGE_ID, user_id=USER_ID, context=submission.context
    )

    assert task is None
    assert workflow.submit_calls == []


async def test_recalculation_whose_submission_raises_sets_the_impact_to_failed_and_raises() -> None:
    workflow = ContextRecordingWorkflow()
    workflow.failures.append(RuntimeError(TASK_SERVER_ERROR))
    submission = build_submission(workflow=workflow)
    store = ImpactReplacingStore(impact=submission.impact, journal=[])
    submitter = StagedImpactCalculationSubmitter(workflow=workflow, impacts=store)

    with pytest.raises(StagedImpactNotSubmittedError) as raised:
        await submitter.recalculate(
            branch_name=BRANCH_NAME, schema_change_id=SCHEMA_CHANGE_ID, user_id=USER_ID, context=submission.context
        )

    assert raised.value.impact_state is UnsubmittedImpactState.FAILED
    assert str(raised.value.__cause__) == TASK_SERVER_ERROR
    assert store.failures == [ImpactFailure(impact_id=submission.impact.uuid, error=NOT_STARTED_ERROR)]
    assert workflow.submit_calls == []
