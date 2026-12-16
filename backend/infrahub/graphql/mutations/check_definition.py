from __future__ import annotations

from typing import TYPE_CHECKING

from graphene import Boolean, Field, InputField, InputObjectType, List, Mutation, NonNull, String

from infrahub.checks.branch_schema import ensure_branch_has_check_instances
from infrahub.checks.models import CheckDefinitionRunSource, RequestCheckDefinitionRun
from infrahub.core.account import ObjectPermission
from infrahub.core.constants import GLOBAL_BRANCH_NAME, PermissionAction
from infrahub.core.manager import NodeManager
from infrahub.core.protocols import CoreCheckDefinition
from infrahub.core.registry import registry
from infrahub.graphql.context import apply_external_context
from infrahub.graphql.types.context import ContextInput
from infrahub.graphql.types.task import TaskInfo
from infrahub.permissions.constants import PermissionDecisionFlag
from infrahub.workflows.catalogue import REQUEST_CHECK_DEFINITION_RUN

if TYPE_CHECKING:
    from graphql import GraphQLResolveInfo

    from ..initialization import GraphqlContext


class CheckDefinitionRequestRunInput(InputObjectType):
    id = InputField(
        String(required=True),
        description="ID or name of the check definition to run",
    )
    nodes = InputField(
        List(of_type=NonNull(String)),
        description=(
            "IDs of the members of the target group to run. Empty or omitted runs every member. "
            "IDs that are not members are ignored. Ignored for a global check."
        ),
    )


class CheckDefinitionRequestRun(Mutation):
    class Arguments:
        data = CheckDefinitionRequestRunInput(required=True)
        context = ContextInput(required=False)
        wait_until_completion = Boolean(
            required=False,
            description="Defaults to true: the call returns after every member has run. False returns the task ID at once.",
        )

    ok = Boolean()
    task = Field(TaskInfo, required=False)

    @classmethod
    async def mutate(
        cls,
        root: dict,  # noqa: ARG003
        info: GraphQLResolveInfo,
        data: CheckDefinitionRequestRunInput,
        context: ContextInput | None = None,
        wait_until_completion: bool = True,
    ) -> CheckDefinitionRequestRun:
        graphql_context: GraphqlContext = info.context
        db = graphql_context.db
        branch = graphql_context.branch
        await apply_external_context(graphql_context=graphql_context, context_input=context)

        # Checked before the definition is read, so the error does not reveal which definitions exist.
        decision = (
            PermissionDecisionFlag.ALLOW_DEFAULT
            if branch.name in {GLOBAL_BRANCH_NAME, registry.default_branch}
            else PermissionDecisionFlag.ALLOW_OTHER
        )
        graphql_context.active_permissions.raise_for_permissions(
            permissions=[
                ObjectPermission(namespace="Core", name="CheckInstance", action=action.value, decision=decision)
                for action in (PermissionAction.CREATE, PermissionAction.UPDATE)
            ]
        )
        await ensure_branch_has_check_instances(db=db, branch_name=branch.name)

        check_definition = await NodeManager.get_one_by_id_or_default_filter(
            db=db, id=str(data.id), kind=CoreCheckDefinition, branch=branch
        )
        repository = await check_definition.repository.get_peer(db=db, raise_on_error=True)
        group_id = await check_definition.targets.get_peer_id(db=db)

        request_model = RequestCheckDefinitionRun(
            branch=branch.name,
            check_definition_id=check_definition.id,
            repository_id=repository.id,
            target_members=list(data.get("nodes") or []) if group_id else [],
            source=CheckDefinitionRunSource.USER,
        )

        workflow_service = graphql_context.active_service.workflow
        if not wait_until_completion:
            workflow = await workflow_service.submit_workflow(
                workflow=REQUEST_CHECK_DEFINITION_RUN,
                context=graphql_context.get_context(),
                parameters={"model": request_model},
            )
            return cls(ok=True, task={"id": workflow.id})

        await workflow_service.execute_workflow(
            workflow=REQUEST_CHECK_DEFINITION_RUN,
            context=graphql_context.get_context(),
            parameters={"model": request_model},
        )
        return cls(ok=True)
