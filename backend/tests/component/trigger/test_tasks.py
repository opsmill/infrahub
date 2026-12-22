import copy
from collections.abc import AsyncGenerator, Generator

import pytest
from prefect.automations import AutomationCore
from prefect.client.orchestration import PrefectClient, get_client
from prefect.events.schemas.automations import EventTrigger as PrefectEventTrigger

from infrahub.trigger.catalogue import builtin_triggers
from infrahub.trigger.models import EventTrigger, TriggerType
from infrahub.trigger.setup import gather_all_automations, setup_triggers
from infrahub.workflows.initialization import setup_deployments, setup_worker_pools


@pytest.fixture
async def prefect_client(prefect_test_fixture: Generator) -> AsyncGenerator[PrefectClient]:
    async with get_client(sync_client=False) as prefect_client:
        yield prefect_client


@pytest.fixture
async def cleanup_automation(prefect_client: PrefectClient) -> AsyncGenerator[None]:
    automations = await gather_all_automations(client=prefect_client)
    for automation in automations:
        await prefect_client.delete_automation(automation.id)
    yield
    # The test reshapes the builtin automations on the shared Prefect server; restore them
    # so later tests, which configure the task manager only once per process, observe a
    # fully-configured state.
    await setup_triggers(
        client=prefect_client, triggers=builtin_triggers, trigger_type=TriggerType.BUILTIN, force_update=True
    )


@pytest.fixture
async def init_prefect(prefect_client: PrefectClient) -> None:
    await setup_worker_pools(client=prefect_client)
    await setup_deployments(client=prefect_client)


async def test_setup_triggers(prefect_client: PrefectClient, init_prefect: None, cleanup_automation: None) -> None:
    report = await setup_triggers(client=prefect_client, triggers=builtin_triggers, trigger_type=TriggerType.BUILTIN)

    assert len(report.deleted) == 0
    assert len(report.updated) == 0
    assert len(report.unchanged) == 0
    assert len(report.created) == len(builtin_triggers)

    automations = await gather_all_automations(client=prefect_client)
    assert len(automations) == len(builtin_triggers)

    # Update 1 Trigger and remove 2 to ensure that setup_triggers is working as expected.
    # Work on a copy: the catalogue is shared process-wide and must stay pristine.
    updated_triggers = copy.deepcopy(builtin_triggers)
    updated_triggers[0].trigger = EventTrigger(events={"new.event.name"})
    report_after = await setup_triggers(
        client=prefect_client, triggers=updated_triggers[:-2], trigger_type=TriggerType.BUILTIN
    )

    assert len(report_after.deleted) == 2
    assert len(report_after.updated) == 1
    assert len(report_after.unchanged) == len(builtin_triggers) - 3
    assert len(report_after.created) == 0

    automations = await gather_all_automations(client=prefect_client)
    assert len(automations) == len(builtin_triggers[:-2])

    # Ensure force_update is working properly
    report_force = await setup_triggers(
        client=prefect_client, triggers=updated_triggers[:-2], trigger_type=TriggerType.BUILTIN, force_update=True
    )
    assert len(report_force.deleted) == 0
    assert len(report_force.updated) == len(builtin_triggers) - 2
    assert len(report_force.unchanged) == 0
    assert len(report_force.created) == 0


async def test_setup_triggers_keeps_one_automation_per_name(
    prefect_client: PrefectClient, init_prefect: None, cleanup_automation: None
) -> None:
    kept_trigger, removed_trigger = builtin_triggers[:2]
    await setup_triggers(
        client=prefect_client, triggers=[kept_trigger, removed_trigger], trigger_type=TriggerType.BUILTIN
    )
    [matching] = [
        item
        for item in await gather_all_automations(client=prefect_client)
        if item.name == kept_trigger.generate_name()
    ]
    stale_ids = {
        await prefect_client.create_automation(
            automation=AutomationCore(
                name=trigger.generate_name(), trigger=PrefectEventTrigger(expect={"stale.event"}), actions=[]
            )
        )
        for trigger in (kept_trigger, removed_trigger)
    }
    removed_ids = {
        item.id
        for item in await gather_all_automations(client=prefect_client)
        if item.name == removed_trigger.generate_name()
    }

    report = await setup_triggers(client=prefect_client, triggers=[kept_trigger], trigger_type=TriggerType.BUILTIN)

    assert {item.id for item in report.deleted} == stale_ids | removed_ids
    assert [item.id for item in await gather_all_automations(client=prefect_client)] == [matching.id]
