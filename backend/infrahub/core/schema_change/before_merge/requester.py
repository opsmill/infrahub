from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.cancellation import finish_despite_cancellation
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.schema_change.before_merge.models import RequestedCalculation
from infrahub.core.schema_change.before_merge.state_reader import BeforeMergeCalculationState
from infrahub.core.schema_change.constants import (
    BEFORE_MERGE_CALCULATION_BRANCH_STATUSES,
    SCHEMA_CHANGE_BEFORE_MERGE_RESULT_SUBMIT_ERROR,
)
from infrahub.core.schema_change.record_errors import MERGE_RECORD_ERRORS
from infrahub.exceptions import BranchNotFoundError, ValidationError, WorkflowOrchestrationError
from infrahub.log import get_logger
from infrahub.workflows.catalogue import SCHEMA_CHANGE_BEFORE_MERGE_RESULT_CALCULATE
from infrahub.workflows.constants import WorkflowTag

if TYPE_CHECKING:
    from collections.abc import Callable

    from infrahub.context import InfrahubContext
    from infrahub.core.schema_change.before_merge.protocols import (
        BeforeMergeCalculationStateSource,
        BeforeMergeRequestStore,
        BranchMergeTaskFinder,
        OpenProposedChangeSource,
    )
    from infrahub.core.schema_change.protocols import BranchStateReader
    from infrahub.core.timestamp import Timestamp
    from infrahub.services.adapters.workflow import InfrahubWorkflow

log = get_logger()


_REUSED_STATES = frozenset({BeforeMergeCalculationState.WAITING, BeforeMergeCalculationState.RUNNING})


class BeforeMergeResultRequester:
    """Start a calculation unless a merge runs on the branch or a calculation waits or runs for it."""

    def __init__(
        self,
        *,
        branch_reader: BranchStateReader,
        merge_task_finder: BranchMergeTaskFinder,
        state_reader: BeforeMergeCalculationStateSource,
        repository: BeforeMergeRequestStore,
        proposed_change_source: OpenProposedChangeSource,
        workflow: InfrahubWorkflow,
        context: InfrahubContext,
        clock: Callable[[], Timestamp],
    ) -> None:
        self.branch_reader = branch_reader
        self.merge_task_finder = merge_task_finder
        self.state_reader = state_reader
        self.repository = repository
        self.proposed_change_source = proposed_change_source
        self.workflow = workflow
        self.context = context
        self.clock = clock

    async def request(self, *, branch_name: str, user_id: str) -> RequestedCalculation:
        """Return the task ID when known and whether this request submitted the calculation.

        Raises:
            ValidationError: The branch is missing or cannot accept a calculation.
            WorkflowOrchestrationError: The calculation could not be submitted.

        """
        if merging := await self._check_branch(branch_name=branch_name):
            return merging

        record = await self.repository.get(branch=branch_name)
        if record is not None and await self.state_reader.read(record=record) in _REUSED_STATES:
            return RequestedCalculation(started=False, task_id=record.task_id)

        return await finish_despite_cancellation(
            self._start(
                branch_name=branch_name, user_id=user_id, expected_impact_id=record.uuid if record is not None else None
            ),
            failure_event="schema_change_before_merge_submission_failed_after_cancellation",
            branch=branch_name,
        )

    async def _check_branch(self, *, branch_name: str) -> RequestedCalculation | None:
        try:
            branch = await self.branch_reader.get_branch(name=branch_name)
        except BranchNotFoundError as error:
            raise ValidationError(input_value=error.message) from error
        if branch.is_default:
            raise ValidationError(input_value="The default branch has no before-merge result.")
        if branch.status is BranchStatus.MERGING:
            task_id = await self.merge_task_finder.find_running(branch_name=branch_name)
            return RequestedCalculation(started=False, task_id=task_id)
        if branch.status not in BEFORE_MERGE_CALCULATION_BRANCH_STATUSES:
            raise ValidationError(f"Cannot run pre-merge schema checks on a branch with status {branch.status.value}.")
        return None

    async def _start(self, *, branch_name: str, user_id: str, expected_impact_id: str | None) -> RequestedCalculation:
        # An error of this read must come before the reservation, which would otherwise wait with no task.
        proposed_change_ids = await self.proposed_change_source.find_open_ids(source_branch=branch_name)
        impact_id = await self.repository.start(
            branch=branch_name, at=self.clock(), user_id=user_id, expected_impact_id=expected_impact_id
        )
        if impact_id is None:
            if merging := await self._check_branch(branch_name=branch_name):
                return merging
            winner = await self.repository.get(branch=branch_name)
            return RequestedCalculation(started=False, task_id=winner.task_id if winner is not None else None)

        try:
            task = await self.workflow.submit_workflow(
                workflow=SCHEMA_CHANGE_BEFORE_MERGE_RESULT_CALCULATE,
                context=self.context,
                parameters={"branch_name": branch_name, "impact_id": impact_id},
                # Tags set while the run executes can be dropped by a later tag update, so they are set here.
                tags=[
                    WorkflowTag.BRANCH.render(identifier=branch_name),
                    *(WorkflowTag.RELATED_NODE.render(identifier=node_id) for node_id in proposed_change_ids),
                ],
            )
        # Local and remote submissions raise different errors, each leaving a running record without a task.
        except Exception as error:
            log.exception("schema_change_before_merge_not_submitted", branch=branch_name, impact_id=impact_id)
            try:
                await self.repository.fail(impact_id=impact_id, error=SCHEMA_CHANGE_BEFORE_MERGE_RESULT_SUBMIT_ERROR)
            except MERGE_RECORD_ERRORS:
                log.exception("schema_change_before_merge_not_failed", branch=branch_name, impact_id=impact_id)
            raise WorkflowOrchestrationError(message=SCHEMA_CHANGE_BEFORE_MERGE_RESULT_SUBMIT_ERROR) from error

        task_id = str(task.id)
        try:
            await self.repository.set_task(impact_id=impact_id, task_id=task_id)
        except MERGE_RECORD_ERRORS:
            log.exception(
                "schema_change_before_merge_task_not_recorded", branch=branch_name, impact_id=impact_id, task_id=task_id
            )
        return RequestedCalculation(started=True, task_id=task_id)
