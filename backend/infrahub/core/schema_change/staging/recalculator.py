from __future__ import annotations

from typing import TYPE_CHECKING, NoReturn

from infrahub.core.schema_change.staging.apply_state import describe_apply_ended_during_request
from infrahub.exceptions import (
    StagedSchemaChangeApplyUnfinishedError,
    StagedSchemaChangeNotFoundError,
    StagedSchemaChangeReplacedDuringRecalculationError,
)

if TYPE_CHECKING:
    from infrahub.context import InfrahubContext
    from infrahub.core.schema_change.staging.apply_gate import StagedApplyGate
    from infrahub.core.schema_change.staging.calculation_submitter import StagedImpactCalculationSubmitter
    from infrahub.workflows.models import WorkflowInfo


class StagedImpactRecalculator:
    """Recalculates the impact of the schema change staged on a branch, unless an apply of it runs or stopped with its worker."""

    def __init__(self, *, gate: StagedApplyGate, submitter: StagedImpactCalculationSubmitter) -> None:
        self.gate = gate
        self.submitter = submitter

    async def recalculate(self, *, branch_name: str, user_id: str, context: InfrahubContext) -> WorkflowInfo:
        """Replace the impact of the schema change staged on a branch with a running one, and return the task that calculates it.

        Raises:
            StagedSchemaChangeApplyUnfinishedError: When an apply of the staged schema change runs, or stopped with
                its worker, or when the replacement found a running apply that ended before the change was read again.
            StagedSchemaChangeNotFoundError: When the branch holds no staged schema change.
            StagedSchemaChangeReplacedDuringRecalculationError: When a staging replaced the staged schema change after
                it was read; nothing is recalculated.
            StagedImpactNotSubmittedError: When the submission of the calculation raises.

        """
        staged = await self.gate.refuse_unfinished_apply(branch_name=branch_name)
        if staged is None:
            raise StagedSchemaChangeNotFoundError(branch_name=branch_name)
        schema_change_id = str(staged.schema_change.uuid)
        task = await self.submitter.recalculate(
            branch_name=branch_name, schema_change_id=schema_change_id, user_id=user_id, context=context
        )
        if task is None:
            await self._refuse_unwritten_replacement(branch_name=branch_name, schema_change_id=schema_change_id)
        return task

    async def _refuse_unwritten_replacement(self, *, branch_name: str, schema_change_id: str) -> NoReturn:
        # The replacement also writes nothing when a staging replaced the change or an apply started after the read.
        current = await self.gate.read(branch_name=branch_name)
        if current is None:
            raise StagedSchemaChangeNotFoundError(branch_name=branch_name)
        if current.refusal is not None:
            raise StagedSchemaChangeApplyUnfinishedError(input_value=current.refusal)
        if str(current.staged.schema_change.uuid) != schema_change_id:
            raise StagedSchemaChangeReplacedDuringRecalculationError(branch_name=branch_name)
        raise StagedSchemaChangeApplyUnfinishedError(
            input_value=describe_apply_ended_during_request(branch_name=branch_name)
        )
