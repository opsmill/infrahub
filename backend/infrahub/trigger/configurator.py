from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from infrahub.core.template_fingerprint.collector import TemplateFingerprintCollector

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from contextlib import AbstractAsyncContextManager

    from prefect.events.schemas.automations import Automation

    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.template_fingerprint.models import SchemaFingerprints
    from infrahub.trigger.models import TriggerDefinition


class SchemaLoader(Protocol):
    async def load(self) -> dict[str, SchemaBranch]: ...


class TemplateTriggerSource(Protocol):
    async def gather(self) -> list[TriggerDefinition]: ...


class AutomationStore(Protocol):
    async def read_all(self) -> list[Automation]: ...

    async def configure(self, triggers: Sequence[TriggerDefinition]) -> None: ...


class PlaceholderRecorder(Protocol):
    async def record_missing(self, automations: Sequence[Automation], schemas: Sequence[SchemaFingerprints]) -> int: ...


class TriggerConfigurator:
    """Configure every trigger, recording the fingerprints that placeholder automations hold before they are deleted.

    The display label and HFID definitions are read under the family locks, so a setup for a newer schema cannot write
    its automations between this read and the forced update that would overwrite them.
    """

    def __init__(
        self,
        locks: Callable[[], AbstractAsyncContextManager[None]],
        schema_loader: SchemaLoader,
        template_trigger_gatherer: TemplateTriggerSource,
        automations: AutomationStore,
        recorder: PlaceholderRecorder,
    ) -> None:
        self._locks = locks
        self._schema_loader = schema_loader
        self._template_trigger_gatherer = template_trigger_gatherer
        self._automations = automations
        self._recorder = recorder

    async def configure_all(self, other_triggers: Sequence[TriggerDefinition]) -> int:
        """Configure the given triggers and the template triggers, and return the number of fingerprints recorded."""
        async with self._locks():
            schema_branches = await self._schema_loader.load()
            template_triggers = await self._template_trigger_gatherer.gather()
            # The fingerprints commit before any automation is deleted, so an interrupted run loses none of them.
            created = await self._recorder.record_missing(
                automations=await self._automations.read_all(),
                schemas=TemplateFingerprintCollector(schema_branches=schema_branches).collect_all(),
            )
            await self._automations.configure(triggers=[*template_triggers, *other_triggers])
        return created
