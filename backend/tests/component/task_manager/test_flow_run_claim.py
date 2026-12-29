from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from prefect import flow
from prefect.client.schemas.objects import State, StateType
from prefect.client.schemas.responses import SetStateStatus

if TYPE_CHECKING:
    from prefect.client.orchestration import PrefectClient


@flow
def _claimed_flow() -> None:
    """A flow used only to create flow runs whose states the test drives."""


@pytest.mark.parametrize("final_state", [StateType.COMPLETED, StateType.FAILED, StateType.CRASHED])
async def test_refuses_the_claim_of_a_finished_run(prefect_client: PrefectClient, final_state: StateType) -> None:
    flow_run = await prefect_client.create_flow_run(flow=_claimed_flow, state=State(type=final_state))

    claim = await prefect_client.set_flow_run_state(flow_run_id=flow_run.id, state=State(type=StateType.PENDING))

    stored_state = (await prefect_client.read_flow_run(flow_run.id)).state
    assert stored_state is not None
    assert (claim.status, stored_state.type) == (SetStateStatus.ABORT, final_state)


async def test_accepts_the_claim_of_a_failed_run_scheduled_again(prefect_client: PrefectClient) -> None:
    flow_id = await prefect_client.create_flow(_claimed_flow)
    deployment_id = await prefect_client.create_deployment(flow_id=flow_id, name="claimed-flow")
    flow_run = await prefect_client.create_flow_run_from_deployment(deployment_id, state=State(type=StateType.FAILED))
    await prefect_client.set_flow_run_state(flow_run_id=flow_run.id, state=State(type=StateType.SCHEDULED))

    claim = await prefect_client.set_flow_run_state(flow_run_id=flow_run.id, state=State(type=StateType.PENDING))

    assert claim.status == SetStateStatus.ACCEPT
