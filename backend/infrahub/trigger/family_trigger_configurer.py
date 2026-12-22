from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from prefect.client.orchestration import get_client as get_prefect_client

from infrahub.trigger.setup import setup_triggers

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.trigger.models import TriggerDefinition, TriggerSetupReport, TriggerType


class TriggerGatherer(Protocol):
    async def gather(self) -> Sequence[TriggerDefinition]: ...


class FamilyTriggerConfigurer:
    """Configure in the task manager the automations of one trigger type from the definitions the gatherer returns."""

    def __init__(self, trigger_type: TriggerType, gatherer: TriggerGatherer) -> None:
        self._trigger_type = trigger_type
        self._gatherer = gatherer

    async def configure(self) -> TriggerSetupReport:
        triggers = await self._gatherer.gather()
        async with get_prefect_client(sync_client=False) as prefect_client:
            return await setup_triggers(client=prefect_client, triggers=triggers, trigger_type=self._trigger_type)
