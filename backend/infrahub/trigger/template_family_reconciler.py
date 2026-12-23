from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from infrahub.core.template_fingerprint.planner import TemplateFingerprintPlanner

if TYPE_CHECKING:
    from collections.abc import Sequence
    from contextlib import AbstractAsyncContextManager

    from prefect.events.schemas.automations import Automation

    from infrahub.core.template_fingerprint.models import (
        FingerprintPlan,
        RecordedFingerprint,
        SchemaFingerprints,
        TemplateFamily,
    )
    from infrahub.events.models import EventContext
    from infrahub.trigger.models import TriggerSetupReport


class FamilyTriggerSource(Protocol):
    async def existing(self) -> list[Automation]: ...

    async def configure(self) -> TriggerSetupReport: ...


class SchemaFingerprintSource(Protocol):
    def collect(self, family: TemplateFamily) -> SchemaFingerprints: ...


class FingerprintReader(Protocol):
    async def get_by_family(self, family: TemplateFamily) -> list[RecordedFingerprint]: ...


class PlaceholderRecorder(Protocol):
    async def record_missing(self, automations: Sequence[Automation], schemas: Sequence[SchemaFingerprints]) -> int: ...


class PlanRefresher(Protocol):
    async def apply(self, plan: FingerprintPlan, branch_name: str | None, context: EventContext) -> None: ...


@dataclass(frozen=True)
class TemplateFamilyReconciliation:
    report: TriggerSetupReport
    plan: FingerprintPlan


class TemplateFamilyReconciler:
    """Align the automations and fingerprint records of one template family with the schema, and recompute the changed kinds of the event branch.

    Every step runs under the configuration lock of the family, so a concurrent run reads the records this one wrote.
    """

    def __init__(
        self,
        family: TemplateFamily,
        default_branch: str,
        lock: AbstractAsyncContextManager[None],
        triggers: FamilyTriggerSource,
        schema: SchemaFingerprintSource,
        records: FingerprintReader,
        placeholder_recorder: PlaceholderRecorder,
        refresher: PlanRefresher,
    ) -> None:
        self._family = family
        self._default_branch = default_branch
        self._lock = lock
        self._triggers = triggers
        self._schema = schema
        self._records = records
        self._placeholder_recorder = placeholder_recorder
        self._refresher = refresher

    async def reconcile(
        self, branch_name: str | None, branch_deleted: bool, context: EventContext
    ) -> TemplateFamilyReconciliation:
        """Carry over the fingerprints of the placeholders, configure the automations, then apply the plan."""
        planner = TemplateFingerprintPlanner(
            default_branch=self._default_branch, event_branch=branch_name, branch_deleted=branch_deleted
        )
        async with self._lock:
            schema = self._schema.collect(family=self._family)
            # The fingerprints are written before the automation setup deletes the placeholders that hold them.
            await self._placeholder_recorder.record_missing(
                automations=await self._triggers.existing(), schemas=[schema]
            )
            report = await self._triggers.configure()
            plan = planner.plan(schema=schema, recorded=await self._records.get_by_family(family=self._family))
            await self._refresher.apply(plan=plan, branch_name=branch_name, context=context)
        return TemplateFamilyReconciliation(report=report, plan=plan)
