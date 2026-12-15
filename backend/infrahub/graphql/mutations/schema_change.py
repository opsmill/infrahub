from __future__ import annotations

from typing import TYPE_CHECKING

from graphene import Boolean, Field, InputObjectType, Mutation, ObjectType, String

from infrahub.branch.status_checker import BranchStatusChecker
from infrahub.core.constants import GlobalPermissions
from infrahub.core.merge.write_blocker import MergeWriteBlocker
from infrahub.core.registry import registry
from infrahub.core.schema_change.factory import (
    build_schema_change_impact_repository,
    build_staged_apply_gate,
    build_staged_impact_calculation_submitter,
    build_staged_schema_change_discarder,
)
from infrahub.core.schema_change.staging.staged_schema_cache_registry import get_staged_schema_cache
from infrahub.core.timestamp import Timestamp
from infrahub.events import EventMeta
from infrahub.events.schema_change_action import SchemaChangeDiscardedEvent
from infrahub.exceptions import (
    AuthorizationError,
    StagedSchemaChangeNotFoundError,
    StagedSchemaChangeReplacedError,
    ValidationError,
)
from infrahub.graphql.context import apply_external_context
from infrahub.graphql.static_before_merge.scenarios import STATIC_BEFORE_MERGE_TASK_ID, select_before_merge_scenario
from infrahub.graphql.types.context import ContextInput
from infrahub.log import get_log_data
from infrahub.permissions import define_global_permission_from_branch
from infrahub.worker import WORKER_IDENTITY
from infrahub.workflows.catalogue import SCHEMA_CHANGE_STAGED_APPLY

from ..types.task import TaskInfo

if TYPE_CHECKING:
    from graphql import GraphQLResolveInfo

    from infrahub.core.schema_change.staging.apply_gate import StagedApplyGate

    from ..initialization import GraphqlContext


def _validate_schema_permission(graphql_context: GraphqlContext) -> None:
    graphql_context.active_permissions.raise_for_permission(
        permission=define_global_permission_from_branch(
            permission=GlobalPermissions.MANAGE_SCHEMA, branch_name=graphql_context.branch.name
        )
    )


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
        db = graphql_context.db

        _validate_schema_permission(graphql_context=graphql_context)
        await apply_external_context(graphql_context=graphql_context, context_input=context)
        await BranchStatusChecker(db=db, merge_write_blocker=MergeWriteBlocker(cache=service.cache)).check(
            branch=branch
        )

        gate = _build_staged_apply_gate(graphql_context=graphql_context)
        staged = await gate.refuse_unfinished_apply(branch_name=branch.name)
        if staged is None:
            raise StagedSchemaChangeNotFoundError(branch_name=branch.name)
        impact_id = await build_schema_change_impact_repository(db=db).replace_staged_impact(
            branch=branch.name,
            schema_change_id=str(staged.schema_change.uuid),
            at=Timestamp(),
            user_id=graphql_context.active_account_session.account_id,
            allows_running_apply=False,
        )
        if impact_id is None:
            # The statement also writes nothing when an apply started after the first read.
            await gate.refuse_unfinished_apply(branch_name=branch.name)
            raise StagedSchemaChangeNotFoundError(branch_name=branch.name)

        submitter = build_staged_impact_calculation_submitter(db=db, workflow=service.workflow)
        workflow = await submitter.submit(
            branch_name=branch.name, impact_id=impact_id, context=graphql_context.get_context()
        )
        return SchemaChangeStagedTaskResult(ok=True, task={"id": workflow.id})


REVIEWED_SCHEMA_CHANGE_DESCRIPTION = (
    "The ID of the staged schema change that you reviewed. The request is refused when the branch stages another one."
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

        _validate_schema_permission(graphql_context=graphql_context)
        await apply_external_context(graphql_context=graphql_context, context_input=context)
        await BranchStatusChecker(
            db=graphql_context.db, merge_write_blocker=MergeWriteBlocker(cache=service.cache)
        ).check(branch=branch)

        staged = await _build_staged_apply_gate(graphql_context=graphql_context).refuse_unfinished_apply(
            branch_name=branch.name
        )
        if staged is None:
            raise StagedSchemaChangeNotFoundError(branch_name=branch.name)
        if staged.schema_change.uuid != schema_change_id:
            raise StagedSchemaChangeReplacedError(branch_name=branch.name, schema_change_id=schema_change_id)

        workflow = await service.workflow.submit_workflow(
            workflow=SCHEMA_CHANGE_STAGED_APPLY,
            context=graphql_context.get_context(),
            parameters={"branch_name": branch.name, "schema_change_id": schema_change_id},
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

        _validate_schema_permission(graphql_context=graphql_context)
        await apply_external_context(graphql_context=graphql_context, context_input=context)

        service = graphql_context.active_service
        discarder = build_staged_schema_change_discarder(
            db=graphql_context.db,
            cache=service.cache,
            worker_liveness=service.component,
            staged_schemas=get_staged_schema_cache(),
        )
        await discarder.discard(branch_name=branch.name, schema_change_id=schema_change_id)

        await graphql_context.active_service.event.send(
            event=SchemaChangeDiscardedEvent(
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
        )
        return SchemaChangeStagedDiscardResult(ok=True)


class SchemaChangeBeforeMergeResultCalculateInput(InputObjectType):
    branch = String(
        required=True, description="Name of the branch that would be merged. The default branch is refused."
    )


class SchemaChangeBeforeMergeResultCalculate(Mutation):
    class Arguments:
        data = SchemaChangeBeforeMergeResultCalculateInput(required=True)

    ok = Boolean(required=True)
    started = Boolean(
        required=True,
        description=(
            "True when this request started a calculation. False when a calculation was already scheduled or running "
            "for the branch, or when the branch is merging; `task` is then that task."
        ),
    )
    task = Field(
        TaskInfo, required=False, description="Null only when the branch is merging and no task of the merge was found."
    )

    @classmethod
    async def mutate(
        cls,
        root: dict,  # noqa: ARG003
        info: GraphQLResolveInfo,
        data: SchemaChangeBeforeMergeResultCalculateInput,
    ) -> SchemaChangeBeforeMergeResultCalculate:
        graphql_context: GraphqlContext = info.context
        if graphql_context.account_session is None or not graphql_context.account_session.authenticated:
            raise AuthorizationError("Authentication is required to perform this operation")
        branch_name = str(data.branch)
        if branch_name == registry.default_branch:
            raise ValidationError("The default branch has no before-merge result.")
        scenario = select_before_merge_scenario(branch_name=branch_name, default_branch=registry.default_branch)
        running = scenario is not None and scenario.calculation_running
        return cls(ok=True, started=not running, task={"id": STATIC_BEFORE_MERGE_TASK_ID})
