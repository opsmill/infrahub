from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

import httpx
from prefect import get_run_logger
from prefect.context import AsyncClientContext, FlowRunContext
from prefect.exceptions import ObjectNotFound
from prefect.runtime import flow_run

from infrahub.core.constants import GLOBAL_BRANCH_NAME
from infrahub.core.registry import registry
from infrahub.tasks.registry import refresh_branches

from .constants import TAG_NAMESPACE, WorkflowTag

WORKFLOW_TYPE_TAG_PREFIX = WorkflowTag.WORKFLOWTYPE.render(identifier="")

if TYPE_CHECKING:
    import logging
    from uuid import UUID

    from prefect.client.orchestration import PrefectClient

    from infrahub.database import InfrahubDatabase
    from infrahub.services import InfrahubComponent


async def add_tags(
    branches: list[str] | None = None,
    nodes: list[str] | None = None,
    others: list[str] | None = None,
    namespace: bool = True,
    db_change: bool = False,
) -> None:
    """Add metadata tags to the current Prefect flow run for observability and filtering.

    Tags are applied via the Prefect API and appear in the Prefect UI, enabling operators
    to filter flow runs by branch, related node, or custom labels. The update goes through
    the running flow's Prefect client, so it opens no connection of its own. A run without a
    workflow-type tag, such as a flow called from another flow, takes the one of its closest parent run;
    when a parent run cannot be read, the run gets no workflow-type tag.

    Args:
        branches: Branch names to tag. Each becomes a WorkflowTag.BRANCH tag.
            Global branch is excluded.
        nodes: Node IDs to tag. Each becomes a WorkflowTag.RELATED_NODE tag.
        others: Arbitrary string tags to add as-is.
        namespace: Whether to add the TAG_NAMESPACE tag (default True).
        db_change: Whether to add a WorkflowTag.DATABASE_CHANGE tag, indicating
            the flow run modifies the database.

    """
    current_flow_run_id = flow_run.id
    current_tags: list[str] = flow_run.tags
    branch_tags = (
        [
            WorkflowTag.BRANCH.render(identifier=branch_name)
            for branch_name in branches
            if branch_name != GLOBAL_BRANCH_NAME
        ]
        if branches
        else []
    )
    node_tags = [WorkflowTag.RELATED_NODE.render(identifier=node_id) for node_id in nodes] if nodes else []
    others_tags = others or []
    new_tags = set(current_tags + branch_tags + node_tags + others_tags)
    if namespace:
        new_tags.add(TAG_NAMESPACE)
    if db_change:
        new_tags.add(WorkflowTag.DATABASE_CHANGE.render())
    async with AsyncClientContext.get_or_create() as client_ctx:
        if not any(tag.startswith(WORKFLOW_TYPE_TAG_PREFIX) for tag in new_tags):
            # The inherited type only helps filtering, so a failed read must not replace the error a failure path raises.
            try:
                new_tags.update(await _inherited_workflow_type_tags(client=client_ctx.client))
            except (ObjectNotFound, httpx.HTTPError):
                get_run_logger().warning("Failed to read the workflow type of a parent flow run", exc_info=True)
        await client_ctx.client.update_flow_run(flow_run_id=current_flow_run_id, tags=list(new_tags))


async def _inherited_workflow_type_tags(client: PrefectClient) -> set[str]:
    """Return the workflow-type tags of the closest parent run that has one.

    A flow called from another flow runs without a deployment, so it gets no workflow-type tag of its own.
    """
    flow_run_context = FlowRunContext.get()
    current_run = flow_run_context.flow_run if flow_run_context else None
    parent_task_run_id: UUID | None = current_run.parent_task_run_id if current_run else None
    while parent_task_run_id is not None:
        parent_task_run = await client.read_task_run(task_run_id=parent_task_run_id)
        if parent_task_run.flow_run_id is None:
            return set()
        parent = await client.read_flow_run(flow_run_id=parent_task_run.flow_run_id)
        type_tags = {tag for tag in parent.tags if tag.startswith(WORKFLOW_TYPE_TAG_PREFIX)}
        if type_tags:
            return type_tags
        parent_task_run_id = parent.parent_task_run_id
    return set()


async def add_branch_tag(branch_name: str) -> None:
    await add_tags(branches=[branch_name])


async def add_related_node_tag(node_id: str) -> None:
    await add_tags(nodes=[node_id])


async def wait_for_schema_to_converge(
    branch_name: str, component: InfrahubComponent, db: InfrahubDatabase, log: logging.Logger | logging.LoggerAdapter
) -> None:
    has_converged = False
    branch_id = branch_name
    if branch := registry.branch.get(branch_name):
        branch_id = str(branch.get_uuid())

    delay = 0.2
    max_iterations = delay * 5 * 30
    iteration = 0
    while not has_converged:
        workers = await component.list_workers(branch=branch_id, schema_hash=True)

        hashes = {worker.schema_hash for worker in workers if worker.active}
        if len(hashes) == 1:
            has_converged = True
        else:
            await asyncio.sleep(delay=delay)

        if iteration >= max_iterations:
            log.warning(
                f"Schema had not converged after {delay * iteration:.2f} seconds, refreshing schema on local worker manually"
            )
            await refresh_branches(db=db)
            return

        iteration += 1

    log.info(f"Schema converged after {delay * iteration:.2f} seconds")
