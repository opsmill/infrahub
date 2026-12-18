from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.display_labels.gather import gather_trigger_display_labels_jinja2
from infrahub.hfid.gather import gather_trigger_hfid

if TYPE_CHECKING:
    from infrahub.trigger.models import TriggerDefinition


class TemplateTriggerGatherer:
    """Gather the display label and HFID trigger definitions from the schema of every branch in scope."""

    async def gather(self) -> list[TriggerDefinition]:
        return [*await gather_trigger_display_labels_jinja2(), *await gather_trigger_hfid()]
