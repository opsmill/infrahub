from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.trigger.setup import gather_all_automations, setup_triggers

if TYPE_CHECKING:
    from collections.abc import Sequence

    from prefect.client.orchestration import PrefectClient
    from prefect.events.schemas.automations import Automation

    from infrahub.trigger.models import TriggerDefinition


class PrefectAutomationStore:
    """Read and configure the automations of the task manager."""

    def __init__(self, client: PrefectClient) -> None:
        self._client = client

    async def read_all(self) -> list[Automation]:
        return await gather_all_automations(client=self._client)

    async def configure(self, triggers: Sequence[TriggerDefinition]) -> None:
        """Create or update the automations of the triggers, and delete every other automation."""
        await setup_triggers(client=self._client, triggers=triggers, force_update=True)
