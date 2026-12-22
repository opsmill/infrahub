from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from infrahub.log import get_logger

if TYPE_CHECKING:
    from infrahub.core.template_fingerprint.models import FingerprintKey, FingerprintPlan, RecordedFingerprint
    from infrahub.events.models import EventContext
    from infrahub.services.adapters.workflow import InfrahubWorkflow
    from infrahub.workflows.models import WorkflowDefinition


class FingerprintWriter(Protocol):
    async def delete(self, keys: list[FingerprintKey]) -> None: ...

    async def upsert(self, records: list[RecordedFingerprint]) -> tuple[str, ...]: ...


class TemplateFingerprintRefresher:
    """Carry out the plan of one template family: delete stale records, request the recomputes, then record."""

    def __init__(
        self,
        repository: FingerprintWriter,
        workflow: InfrahubWorkflow,
        recompute_workflow: WorkflowDefinition,
    ) -> None:
        self._repository = repository
        self._workflow = workflow
        self._recompute_workflow = recompute_workflow

    async def apply(self, plan: FingerprintPlan, branch_name: str | None, context: EventContext) -> None:
        """Submit one recompute per kind of the plan on the branch, then record its fingerprints.

        A submission that raises leaves the records of the branch unchanged, so the next run submits again.
        """
        await self._repository.delete(keys=plan.to_delete)
        for kind in plan.to_recompute:
            await self._workflow.submit_workflow(
                workflow=self._recompute_workflow,
                context=context,
                parameters={"branch_name": branch_name, "kind": kind},
            )
        skipped_branches = await self._repository.upsert(records=plan.to_record)
        if skipped_branches:
            get_logger().debug(f"Template fingerprints not recorded for deleted branches {list(skipped_branches)}")
