from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.schema_change.constants import SCHEMA_CHANGE_STAGED_IMPACT_NOT_STARTED_ERROR
from infrahub.log import get_logger
from infrahub.workflows.catalogue import SCHEMA_CHANGE_STAGED_IMPACT_CALCULATE

if TYPE_CHECKING:
    from infrahub.context import InfrahubContext
    from infrahub.core.schema_change.protocols import StagedImpactStore
    from infrahub.services.adapters.workflow import InfrahubWorkflow
    from infrahub.workflows.models import WorkflowInfo

log = get_logger()


class StagedImpactCalculationSubmitter:
    """Submits the calculation of a running impact, and sets the impact to failed when the submission raises."""

    def __init__(self, workflow: InfrahubWorkflow, impacts: StagedImpactStore) -> None:
        self.workflow = workflow
        self.impacts = impacts

    async def submit(self, *, branch_name: str, impact_id: str, context: InfrahubContext) -> WorkflowInfo:
        """Submit the calculation of the running impact of the schema change that is staged on a branch.

        Returns:
            The task of the calculation.

        Raises:
            Exception: The error of the submission, after the impact is set to failed.

        """
        try:
            return await self.workflow.submit_workflow(
                workflow=SCHEMA_CHANGE_STAGED_IMPACT_CALCULATE,
                context=context,
                parameters={"branch_name": branch_name, "impact_id": impact_id},
            )
        # Every error leaves a running impact that no task calculates, whatever the workflow adapter raised.
        except Exception:
            log.exception("schema_change_staged_impact_not_submitted", branch=branch_name, impact_id=impact_id)
            await self.impacts.fail_impact(impact_id=impact_id, error=SCHEMA_CHANGE_STAGED_IMPACT_NOT_STARTED_ERROR)
            raise
