from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from prefect import flow
from prefect.client.schemas.objects import FlowRunPolicy, State, StateType
from prefect.client.schemas.responses import SetStateStatus

if TYPE_CHECKING:
    from uuid import UUID

    from prefect.client.orchestration import PrefectClient
    from prefect.client.schemas.responses import OrchestrationResult


@flow
def _claimed_flow() -> None:
    """A flow used only to create flow runs whose states the test drives."""


@flow(retries=1, retry_delay_seconds=60)
def _retried_flow() -> None:
    """A flow used only to create flow runs that wait for an automatic retry."""


async def claim(prefect_client: PrefectClient, flow_run_id: UUID) -> OrchestrationResult:
    return await prefect_client.set_flow_run_state(flow_run_id=flow_run_id, state=State(type=StateType.PENDING))


async def read_state(prefect_client: PrefectClient, flow_run_id: UUID) -> State:
    state = (await prefect_client.read_flow_run(flow_run_id)).state
    assert state is not None
    return state


@pytest.mark.parametrize("final_state", [StateType.COMPLETED, StateType.FAILED, StateType.CRASHED])
async def test_refuses_the_claim_of_a_finished_run(prefect_client: PrefectClient, final_state: StateType) -> None:
    flow_run = await prefect_client.create_flow_run(flow=_claimed_flow, state=State(type=final_state))

    result = await claim(prefect_client, flow_run.id)

    state = await read_state(prefect_client, flow_run.id)
    assert (result.status, state.type) == (SetStateStatus.ABORT, final_state)


async def test_refuses_the_claim_of_a_failed_run_at_the_concurrency_limit(prefect_client: PrefectClient) -> None:
    flow_id = await prefect_client.create_flow(_claimed_flow)
    deployment_id = await prefect_client.create_deployment(flow_id=flow_id, name="limited", concurrency_limit=1)
    holder = await prefect_client.create_flow_run_from_deployment(deployment_id)
    assert (await claim(prefect_client, holder.id)).status == SetStateStatus.ACCEPT
    flow_run = await prefect_client.create_flow_run_from_deployment(deployment_id, state=State(type=StateType.FAILED))

    result = await claim(prefect_client, flow_run.id)

    state = await read_state(prefect_client, flow_run.id)
    assert (result.status, state.type) == (SetStateStatus.ABORT, StateType.FAILED)


async def test_refuses_the_claim_of_a_run_waiting_for_an_automatic_retry(prefect_client: PrefectClient) -> None:
    flow_run = await prefect_client.create_flow_run(flow=_retried_flow, state=State(type=StateType.RUNNING))
    await prefect_client.set_flow_run_state(flow_run_id=flow_run.id, state=State(type=StateType.FAILED))

    result = await claim(prefect_client, flow_run.id)

    state = await read_state(prefect_client, flow_run.id)
    assert (result.status, state.name) == (SetStateStatus.ABORT, "AwaitingRetry")


async def test_accepts_the_claim_of_a_run_scheduled_again_after_it_crashed_during_a_retry(
    prefect_client: PrefectClient,
) -> None:
    flow_id = await prefect_client.create_flow(_retried_flow)
    deployment_id = await prefect_client.create_deployment(flow_id=flow_id, name="retried")
    flow_run = await prefect_client.create_flow_run_from_deployment(deployment_id)
    await prefect_client.update_flow_run(flow_run.id, empirical_policy=FlowRunPolicy(retries=1, retry_delay=60))
    for state_type in (StateType.PENDING, StateType.RUNNING, StateType.FAILED, StateType.CRASHED, StateType.SCHEDULED):
        await prefect_client.set_flow_run_state(flow_run_id=flow_run.id, state=State(type=state_type))

    result = await claim(prefect_client, flow_run.id)

    assert result.status == SetStateStatus.ACCEPT
