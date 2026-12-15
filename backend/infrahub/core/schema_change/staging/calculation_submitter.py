from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from infrahub.cancellation import finish_despite_cancellation
from infrahub.core.schema_change.constants import SCHEMA_CHANGE_STAGED_IMPACT_NOT_STARTED_ERROR
from infrahub.core.timestamp import Timestamp
from infrahub.log import get_logger
from infrahub.workflows.catalogue import SCHEMA_CHANGE_STAGED_IMPACT_CALCULATE
from infrahub.workflows.constants import WorkflowTag

if TYPE_CHECKING:
    from infrahub.context import InfrahubContext
    from infrahub.core.schema_change.protocols import StagedImpactStore
    from infrahub.services.adapters.workflow import InfrahubWorkflow
    from infrahub.workflows.models import WorkflowInfo

log = get_logger()


@dataclass(frozen=True)
class SubmittedCalculation:
    """The task of a calculation that was submitted."""

    task: WorkflowInfo


@dataclass(frozen=True)
class UnsubmittedCalculation:
    """The error of a submission that raised, and whether the impact is still running because it could not be set to failed."""

    error: Exception
    is_impact_left_running: bool


class StagedImpactCalculationSubmitter:
    """Submits the calculation of a running impact, and tries to set the impact to failed when the submission raises.

    It also replaces the staged impact of a branch with a running one before it submits its calculation.
    """

    def __init__(self, workflow: InfrahubWorkflow, impacts: StagedImpactStore) -> None:
        self.workflow = workflow
        self.impacts = impacts

    async def submit(
        self, *, branch_name: str, impact_id: str, context: InfrahubContext
    ) -> SubmittedCalculation | UnsubmittedCalculation:
        """Submit the calculation of a running impact, and try to set the impact to failed when the submission raises.

        A cancellation of the caller does not stop the submission.

        Returns:
            The task of the calculation, or the error of the submission and whether the impact is left running because
            setting it to failed raised too.

        Raises:
            CancelledError: When the caller is cancelled, after the submission ended.

        """
        return await finish_despite_cancellation(
            self._submit(branch_name=branch_name, impact_id=impact_id, context=context),
            failure_event="schema_change_staged_impact_submission_failed_after_cancellation",
            branch=branch_name,
            impact_id=impact_id,
        )

    async def recalculate(
        self, *, branch_name: str, schema_change_id: str, user_id: str, context: InfrahubContext
    ) -> SubmittedCalculation | UnsubmittedCalculation | None:
        """Replace the staged impact of the branch with a running one, and submit its calculation.

        A cancellation of the caller does not stop the submission of an impact that the database stored.

        Returns:
            The task of the calculation, or the error of the submission and whether the impact is left running; none
            when the branch does not hold that staged schema change or an apply of it is running, and then nothing is
            replaced or submitted.

        Raises:
            CancelledError: When the caller is cancelled, after the submission ended.

        """
        return await finish_despite_cancellation(
            self._recalculate(
                branch_name=branch_name, schema_change_id=schema_change_id, user_id=user_id, context=context
            ),
            failure_event="schema_change_staged_impact_recalculation_failed_after_cancellation",
            branch=branch_name,
            schema_change_id=schema_change_id,
        )

    async def _recalculate(
        self, branch_name: str, schema_change_id: str, user_id: str, context: InfrahubContext
    ) -> SubmittedCalculation | UnsubmittedCalculation | None:
        impact_id = await self.impacts.replace_staged_impact(
            branch=branch_name,
            schema_change_id=schema_change_id,
            at=Timestamp(),
            user_id=user_id,
            allows_running_apply=False,
        )
        if impact_id is None:
            return None
        return await self._submit(branch_name=branch_name, impact_id=impact_id, context=context)

    async def _submit(
        self, branch_name: str, impact_id: str, context: InfrahubContext
    ) -> SubmittedCalculation | UnsubmittedCalculation:
        try:
            task = await self.workflow.submit_workflow(
                workflow=SCHEMA_CHANGE_STAGED_IMPACT_CALCULATE,
                context=context,
                parameters={"branch_name": branch_name, "impact_id": impact_id},
                tags=[WorkflowTag.BRANCH.render(identifier=branch_name)],
            )
        # Every error leaves a running impact that no task calculates, whatever the workflow adapter raised.
        except Exception as error:
            log.exception("schema_change_staged_impact_not_submitted", branch=branch_name, impact_id=impact_id)
            try:
                await self.impacts.fail_impact(impact_id=impact_id, error=SCHEMA_CHANGE_STAGED_IMPACT_NOT_STARTED_ERROR)
            # The caller must receive the error of the submission, whatever the store raised.
            except Exception:
                log.exception("schema_change_staged_impact_not_failed", branch=branch_name, impact_id=impact_id)
                return UnsubmittedCalculation(error=error, is_impact_left_running=True)
            return UnsubmittedCalculation(error=error, is_impact_left_running=False)
        return SubmittedCalculation(task=task)
