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


class PreventClaimOfFailedFlowRun(FlowRunOrchestrationRule):
    """Refuse to move a failed or crashed flow run directly to `Pending`.

    A worker claims a flow run by proposing `Pending`. A worker that still lists the run from an older
    poll would otherwise claim it after it failed on another worker, and run the flow a second time. A
    retry moves the run to `Scheduled` first, which this rule accepts.
    """

    FROM_STATES = {StateType.FAILED, StateType.CRASHED}
    TO_STATES = {StateType.PENDING}

    async def before_transition(
        self,
        initial_state: State | None,
        proposed_state: State | None,  # noqa: ARG002
        context: OrchestrationContext[orm_models.FlowRun, core.FlowRunPolicy],  # noqa: ARG002
    ) -> None:
        if initial_state is None:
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
