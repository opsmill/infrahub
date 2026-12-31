from __future__ import annotations

from typing import TYPE_CHECKING

from prefect.server.orchestration.core_policy import CoreFlowPolicy
from prefect.server.orchestration.rules import FlowRunOrchestrationRule
from prefect.server.schemas.states import StateType

if TYPE_CHECKING:
    from prefect.server.database import orm_models
    from prefect.server.orchestration.rules import (
        BaseOrchestrationRule,
        BaseUniversalTransform,
        OrchestrationContext,
    )
    from prefect.server.schemas import core
    from prefect.server.schemas.states import State

# Repeated here because this package also runs in a Prefect container that does not have the rest of Infrahub.
IN_PROCESS_RETRY = "in_process"


class PreventClaimOfFailedFlowRun(FlowRunOrchestrationRule):
    """Refuse to move a flow run that failed on a worker directly to `Pending`.

    A worker claims a flow run by proposing `Pending`. A worker that still lists the run from an older
    poll would otherwise claim it after it failed or crashed on another worker, or while that worker
    waits to retry it, and run the flow a second time. To run a failed or crashed run again, move it to
    `Scheduled` first, which this rule accepts.
    """

    FROM_STATES = {StateType.FAILED, StateType.CRASHED, StateType.SCHEDULED}
    TO_STATES = {StateType.PENDING}

    async def before_transition(
        self,
        initial_state: State | None,
        proposed_state: State | None,  # noqa: ARG002
        context: OrchestrationContext[orm_models.FlowRun, core.FlowRunPolicy],
    ) -> None:
        if initial_state is None:
            return
        if initial_state.type == StateType.SCHEDULED:
            if context.run.empirical_policy.retry_type != IN_PROCESS_RETRY:
                return
            await self.abort_transition(reason="This run waits for a retry in the worker that already runs it.")
            return
        await self.abort_transition(
            reason=f"This run is in a {initial_state.type.name} state and cannot transition to a PENDING state."
        )


class InfrahubFlowPolicy(CoreFlowPolicy):
    """The rules Prefect applies to each state change of a flow run, preceded by Infrahub's own."""

    @staticmethod
    def priority() -> list[
        type[
            BaseUniversalTransform[orm_models.FlowRun, core.FlowRunPolicy]
            | BaseOrchestrationRule[orm_models.FlowRun, core.FlowRunPolicy]
        ]
    ]:
        # A refused claim must not take a concurrency slot, which later rules do.
        return [PreventClaimOfFailedFlowRun, *CoreFlowPolicy.priority()]


async def provide_infrahub_flow_policy() -> type[InfrahubFlowPolicy]:
    return InfrahubFlowPolicy
