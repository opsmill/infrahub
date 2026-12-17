from __future__ import annotations

from typing import TYPE_CHECKING

from prefect import flow, get_run_logger

from infrahub import lock
from infrahub.context import InfrahubContext  # noqa: TC001 needed for prefect flow
from infrahub.workers.dependencies import get_client, get_workflow
from infrahub.workflows.utils import add_tags

from .instances import CheckInstanceStore
from .members import CheckMemberLoader
from .models import (
    RequestCheckDefinitionRun,  # noqa: TC001 needed for prefect flow
)
from .runner import CheckDefinitionRunner

if TYPE_CHECKING:
    from .models import CheckDefinitionRunSummary


@flow(name="request-check-definition-run", flow_run_name="Run check definition {model.check_definition_id}")
async def request_check_definition_run(
    model: RequestCheckDefinitionRun, context: InfrahubContext
) -> CheckDefinitionRunSummary:
    await add_tags(branches=[model.branch], nodes=[model.check_definition_id])
    log = get_run_logger()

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
