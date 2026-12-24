from __future__ import annotations

from typing import TYPE_CHECKING

from graphene import Boolean, Field, Mutation, ObjectType, String
from prefect.client.orchestration import get_client

from infrahub.core.schema_change.factory import (
    build_before_merge_result_requester,
    build_staged_apply_gate,
    build_staged_impact_recalculator,
    build_staged_schema_change_discarder,
)
from infrahub.events import EventMeta
from infrahub.events.schema_change_action import SchemaChangeDiscardedEvent
from infrahub.exceptions import AuthorizationError
from infrahub.graphql.context import apply_external_context
from infrahub.graphql.types.context import ContextInput
from infrahub.log import get_log_data, get_logger
from infrahub.worker import WORKER_IDENTITY
from infrahub.workflows.catalogue import SCHEMA_CHANGE_STAGED_APPLY
from infrahub.workflows.constants import WorkflowTag

from ..types.task import TaskInfo
from .schema_permission import raise_for_schema_permission

if TYPE_CHECKING:
    from graphql import GraphQLResolveInfo

    from infrahub.core.schema_change.staging.apply_gate import StagedApplyGate

    from ..initialization import GraphqlContext

log = get_logger()


def _build_staged_apply_gate(graphql_context: GraphqlContext) -> StagedApplyGate:
    service = graphql_context.active_service
    return build_staged_apply_gate(db=graphql_context.db, cache=service.cache, worker_liveness=service.component)


class SchemaChangeStagedTaskResult(ObjectType):
    ok = Boolean()
    task = Field(TaskInfo, required=False)


class SchemaChangeStagedDiscardResult(ObjectType):
    ok = Boolean()


class SchemaChangeStagedImpactCalculate(Mutation):
    class Arguments:
        context = ContextInput(required=False)

    Output = SchemaChangeStagedTaskResult

    @classmethod
    async def mutate(
        cls,
        root: dict,  # noqa: ARG003
        info: GraphQLResolveInfo,
        context: ContextInput | None = None,
    ) -> SchemaChangeStagedTaskResult:
        graphql_context: GraphqlContext = info.context
        branch = graphql_context.branch
        service = graphql_context.active_service

        raise_for_schema_permission(graphql_context=graphql_context)
        await apply_external_context(graphql_context=graphql_context, context_input=context)

        recalculator = build_staged_impact_recalculator(
            db=graphql_context.db, workflow=service.workflow, cache=service.cache, worker_liveness=service.component
        )
        task = await recalculator.recalculate(
            branch_name=branch.name,
            user_id=graphql_context.active_account_session.account_id,
            context=graphql_context.get_context(),
        )
        return SchemaChangeStagedTaskResult(ok=True, task={"id": task.id})


REVIEWED_SCHEMA_CHANGE_DESCRIPTION = (
    "The ID of the staged schema change that you reviewed. The request is refused when another schema change is staged "
    "on the branch."
)


class SchemaChangeStagedApply(Mutation):
    class Arguments:
        schema_change_id = String(required=True, description=REVIEWED_SCHEMA_CHANGE_DESCRIPTION)
        context = ContextInput(required=False)

    Output = SchemaChangeStagedTaskResult

    @classmethod
    async def mutate(
        cls,
        root: dict,  # noqa: ARG003
        info: GraphQLResolveInfo,
        schema_change_id: str,
        context: ContextInput | None = None,
    ) -> SchemaChangeStagedTaskResult:
        graphql_context: GraphqlContext = info.context
        branch = graphql_context.branch
        service = graphql_context.active_service

        raise_for_schema_permission(graphql_context=graphql_context)
        await apply_external_context(graphql_context=graphql_context, context_input=context)

        await _build_staged_apply_gate(graphql_context=graphql_context).read_reviewed(
            branch_name=branch.name, schema_change_id=schema_change_id
        )

        workflow = await service.workflow.submit_workflow(
            workflow=SCHEMA_CHANGE_STAGED_APPLY,
            context=graphql_context.get_context(),
            parameters={"branch_name": branch.name, "schema_change_id": schema_change_id},
            tags=[WorkflowTag.BRANCH.render(identifier=branch.name)],
        )
        return SchemaChangeStagedTaskResult(ok=True, task={"id": workflow.id})


class SchemaChangeStagedDiscard(Mutation):
    class Arguments:
        schema_change_id = String(required=True, description=REVIEWED_SCHEMA_CHANGE_DESCRIPTION)
        context = ContextInput(required=False)

    Output = SchemaChangeStagedDiscardResult

    @classmethod
    async def mutate(
        cls,
        root: dict,  # noqa: ARG003
        info: GraphQLResolveInfo,
        schema_change_id: str,
        context: ContextInput | None = None,
    ) -> SchemaChangeStagedDiscardResult:
        graphql_context: GraphqlContext = info.context
        branch = graphql_context.branch

        raise_for_schema_permission(graphql_context=graphql_context)
        await apply_external_context(graphql_context=graphql_context, context_input=context)

        service = graphql_context.active_service
        discarder = build_staged_schema_change_discarder(
            db=graphql_context.db, cache=service.cache, worker_liveness=service.component
        )
        await discarder.discard(branch_name=branch.name, schema_change_id=schema_change_id)

        event = SchemaChangeDiscardedEvent(
            branch_name=branch.name,
            schema_change_id=schema_change_id,
            meta=EventMeta(
                initiator_id=WORKER_IDENTITY,
                request_id=get_log_data().get("request_id", ""),
                account_id=graphql_context.active_account_session.account_id,
                branch=branch,
                context=graphql_context.to_event_context(),
            ),
        )
        try:
            await graphql_context.active_service.event.send(event=event)
        # The discard is written, so a failed send must not report it as failed: a retry would find nothing to discard.
        except Exception:
            log.exception("schema_change_discard_event_not_sent", branch=branch.name, schema_change_id=schema_change_id)
        return SchemaChangeStagedDiscardResult(ok=True)


class SchemaChangeBeforeMergeResultCalculate(Mutation):
    ok = Boolean(required=True)
    started = Boolean(
        required=True,
        description=(
            "True when this request started a calculation. False when a calculation was already scheduled or running "
            "for the branch, or when the branch is merging."
        ),
    )
    task = Field(
        TaskInfo,
        required=False,
        description="The calculation or merge task. Null when its ID is unavailable, including during submission.",
    )

    @classmethod
    async def mutate(
        cls,
        root: dict,  # noqa: ARG003
        info: GraphQLResolveInfo,
    ) -> SchemaChangeBeforeMergeResultCalculate:
        graphql_context: GraphqlContext = info.context
        if graphql_context.account_session is None or not graphql_context.account_session.authenticated:
            raise AuthorizationError("Authentication is required to perform this operation")
        async with get_client(sync_client=False) as client:
            requester = build_before_merge_result_requester(
                db=graphql_context.db,
                workflow=graphql_context.active_service.workflow,
                prefect_client=client,
                context=graphql_context.get_context(),
            )
            requested = await requester.request(
                branch_name=graphql_context.branch.name, user_id=graphql_context.account_session.account_id
            )
        task = {"id": requested.task_id} if requested.task_id is not None else None
        return cls(ok=True, started=requested.started, task=task)
