from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.workflows.catalogue import BRANCH_REBASE_END_STOPPED
from infrahub.workflows.constants import WorkflowTag

from .gate import STOPPED_REBASE_STATES

if TYPE_CHECKING:
    from logging import Logger, LoggerAdapter

    from infrahub.services.adapters.workflow import InfrahubWorkflow

    from .gate import RebaseGate
    from .protocols import RebaseStateStore


class StoppedRebaseScanner:
    """Submits one task for each branch whose rebase stopped with its worker, so that the task ends that rebase.

    A branch whose rebase runs gets no task. The task reads the state of the rebase again, so a second task for a
    branch whose first task has not ended yet changes nothing.
    """

    def __init__(
        self,
        *,
        state_store: RebaseStateStore,
        rebase_gate: RebaseGate,
        workflow: InfrahubWorkflow,
        log: Logger | LoggerAdapter[Logger],
    ) -> None:
        self.state_store = state_store
        self.rebase_gate = rebase_gate
        self.workflow = workflow
        self.log = log

    async def scan(self) -> None:
        """Read each branch that holds the start time of a rebase, and submit the end of each rebase that stopped."""
        for started_rebase in await self.state_store.list_started():
            state = await self.rebase_gate.read_state_of_started_rebase(
                branch_name=started_rebase.name, started_at=started_rebase.rebase_started_at
            )
            if state not in STOPPED_REBASE_STATES:
                continue
            self.log.warning(
                f"The rebase of branch '{started_rebase.name}' that started at "
                f"{started_rebase.rebase_started_at.to_string()} stopped before it ended; submitting the task that "
                "ends it"
            )
            await self.workflow.submit_workflow(
                workflow=BRANCH_REBASE_END_STOPPED,
                parameters={"branch": started_rebase.name},
                tags=[WorkflowTag.BRANCH.render(identifier=started_rebase.name)],
            )
