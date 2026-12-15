from __future__ import annotations

from typing import TYPE_CHECKING

from graphene import Boolean, Field, Mutation, ObjectType

from infrahub.branch.status_checker import BranchStatusChecker
from infrahub.core.constants import GlobalPermissions
from infrahub.core.merge.write_blocker import MergeWriteBlocker
from infrahub.core.schema_change.factory import (
    build_schema_change_impact_repository,
    build_schema_change_repository,
    build_staged_impact_calculation_submitter,
)
from infrahub.core.schema_change.staging.calculation_submitter import UnsubmittedCalculation
from infrahub.core.timestamp import Timestamp
from infrahub.events import EventMeta
from infrahub.events.schema_change_action import SchemaChangeDiscardedEvent
from infrahub.exceptions import StagedSchemaChangeNotFoundError
from infrahub.graphql.context import apply_external_context
from infrahub.graphql.types.context import ContextInput
from infrahub.log import get_log_data, get_logger
from infrahub.permissions import define_global_permission_from_branch
from infrahub.worker import WORKER_IDENTITY

from ..types.task import TaskInfo

if TYPE_CHECKING:
    from graphql import GraphQLResolveInfo

    from ..initialization import GraphqlContext

log = get_logger()


def _validate_schema_permission(graphql_context: GraphqlContext) -> None:
    graphql_context.active_permissions.raise_for_permission(
        permission=define_global_permission_from_branch(
            permission=GlobalPermissions.MANAGE_SCHEMA, branch_name=graphql_context.branch.name
        )
    )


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

        staged = await build_schema_change_repository(db=db).get_staged_schema_change(branch=branch.name)
        if staged is None:
            raise StagedSchemaChangeNotFoundError(branch_name=branch.name)
        impact_id = await build_schema_change_impact_repository(db=db).replace_staged_impact(
            branch=branch.name,
            schema_change_id=str(staged.schema_change.uuid),
            at=Timestamp(),
            user_id=graphql_context.active_account_session.account_id,
        )
        if impact_id is None:
            raise StagedSchemaChangeNotFoundError(branch_name=branch.name)

        submitter = build_staged_impact_calculation_submitter(db=db, workflow=service.workflow)
        submission = await submitter.submit(
            branch_name=branch.name, impact_id=impact_id, context=graphql_context.get_context()
        )
        if isinstance(submission, UnsubmittedCalculation):
            raise submission.error
        return SchemaChangeStagedTaskResult(ok=True, task={"id": submission.task.id})


class SchemaChangeStagedDiscard(Mutation):
    class Arguments:
        context = ContextInput(required=False)

    Output = SchemaChangeStagedDiscardResult

    @classmethod
    async def mutate(
        cls,
        root: dict,  # noqa: ARG003
        info: GraphQLResolveInfo,
        context: ContextInput | None = None,
    ) -> SchemaChangeStagedDiscardResult:
        graphql_context: GraphqlContext = info.context
        branch = graphql_context.branch

        _validate_schema_permission(graphql_context=graphql_context)
        await apply_external_context(graphql_context=graphql_context, context_input=context)

        repository = build_schema_change_repository(db=graphql_context.db)
        discarded_id = await repository.discard_staged_schema_change(branch=branch.name)
        if discarded_id is None:
            raise StagedSchemaChangeNotFoundError(branch_name=branch.name)

        event = SchemaChangeDiscardedEvent(
            branch_name=branch.name,
            schema_change_id=discarded_id,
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
            log.exception("schema_change_discard_event_not_sent", branch=branch.name, schema_change_id=discarded_id)
        return SchemaChangeStagedDiscardResult(ok=True)
