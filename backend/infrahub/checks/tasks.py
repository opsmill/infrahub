from __future__ import annotations

from typing import TYPE_CHECKING

from prefect import flow, get_run_logger

from infrahub import lock
from infrahub.context import InfrahubContext  # noqa: TC001 needed for prefect flow
from infrahub.exceptions import BranchNeedsRebaseError
from infrahub.workers.dependencies import get_client, get_database, get_workflow
from infrahub.workflows.catalogue import REQUEST_CHECK_DEFINITION_RUN
from infrahub.workflows.utils import add_tags

from .branch_schema import branch_has_check_instances
from .instances import CheckInstanceStore
from .members import CheckMemberLoader
from .models import (
    CheckDefinitionRunSource,  # noqa: TC001 needed for prefect flow
    RequestCheckDefinitionRun,  # noqa: TC001 needed for prefect flow
)
from .planner import CheckDefinitionRunPlanner
from .runner import CheckDefinitionRunner

if TYPE_CHECKING:
    from .models import CheckDefinitionRunSummary


@flow(name="request-check-definition-run", flow_run_name="Run check definition {model.check_definition_id}")
async def request_check_definition_run(
    model: RequestCheckDefinitionRun, context: InfrahubContext
) -> CheckDefinitionRunSummary:
    await add_tags(branches=[model.branch], nodes=[model.check_definition_id])
    log = get_run_logger()

    database = await get_database()
    async with database.start_session(read_only=True) as db:
        if not await branch_has_check_instances(db=db, branch_name=model.branch):
            raise BranchNeedsRebaseError(
                identifier=model.branch,
                message=f"Rebase the branch {model.branch} to run check definitions on it",
            )

    client = get_client()
    client.request_context = context.to_request_context()
    runner = CheckDefinitionRunner(
        client=client,
        workflow=get_workflow(),
        context=context,
        instance_store=CheckInstanceStore(client=client, branch=model.branch, lock_registry=lock.registry, log=log),
        member_loader=CheckMemberLoader(client=client, branch=model.branch),
        log=log,
    )
    return await runner.run(model=model)


@flow(name="trigger-check-definition-run", flow_run_name="Run all check definitions")
async def run_check_definitions(
    branch: str,
    source: CheckDefinitionRunSource,
    context: InfrahubContext,
    include_repository_ids: list[str] | None = None,
    exclude_repository_ids: list[str] | None = None,
) -> None:
    await add_tags(branches=[branch])
    log = get_run_logger()

    client = get_client()
    client.request_context = context.to_request_context()
    workflow = get_workflow()
    plan = await CheckDefinitionRunPlanner(client=client, branch=branch).plan(
        source=source, include_repository_ids=include_repository_ids, exclude_repository_ids=exclude_repository_ids
    )

    for name in plan.without_query:
        log.info(f"Skipped the check definition {name} because it has no query")
    for request in plan.requests:
        await workflow.submit_workflow(
            workflow=REQUEST_CHECK_DEFINITION_RUN, context=context, parameters={"model": request}
        )
