from __future__ import annotations

from typing import TYPE_CHECKING, Self

from graphene import Boolean, Field, InputField, InputObjectType, Mutation, String
from opentelemetry import trace

from infrahub.branch.merge_mutation_checker import verify_branch_merge_mutation_allowed
from infrahub.branch.status_checker import MERGE_RECOVERY_REQUIRED_MESSAGE, BranchStatusChecker
from infrahub.core import registry
from infrahub.core.account import GlobalPermission
from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.constants import GlobalPermissions, PermissionDecision
from infrahub.core.manager import NodeManager
from infrahub.core.merge.builder import build_repository_import_guard
from infrahub.core.merge.write_blocker import MergeWriteBlocker
from infrahub.core.protocols import CoreProposedChange
from infrahub.core.rebase.factory import build_rebase_gate
from infrahub.core.rebase.gate import RebaseGate
from infrahub.core.schema_change.factory import build_staged_apply_gate, build_staged_schema_change_guard
from infrahub.database import retry_db_transaction
from infrahub.exceptions import BranchNotFoundError, MergeRecoveryRequiredError, ValidationError
from infrahub.graphql.context import apply_external_context
from infrahub.graphql.field_extractor import extract_graphql_fields
from infrahub.graphql.types.context import ContextInput
from infrahub.log import get_logger
from infrahub.proposed_change.constants import ProposedChangeState
from infrahub.workflows.catalogue import (
    BRANCH_CREATE,
    BRANCH_DELETE,
    BRANCH_MERGE_MUTATION,
    BRANCH_REBASE,
    BRANCH_VALIDATE,
)
from infrahub.workflows.constants import WorkflowPriority

from ..types import BranchType
from ..types.task import TaskInfo
from .models import BranchCreateModel

if TYPE_CHECKING:
    from graphql import GraphQLResolveInfo

    from ..initialization import GraphqlContext


log = get_logger()


class BranchCreateInput(InputObjectType):
    id = String(required=False)
    name = String(required=True)
    description = String(required=False)
    origin_branch = InputField(
        String(required=False),
        deprecation_reason="Branches can only be created from the default branch. Will be removed after version 1.12.",
    )
    branched_from = InputField(
        String(required=False),
        deprecation_reason="branched_from is set by the server and cannot be provided. Will be removed after version 1.12.",
    )
    sync_with_git = Boolean(required=False)
    is_isolated = InputField(
        Boolean(required=False),
        deprecation_reason="Non-isolated mode is not supported anymore. Will be removed after version 1.12.",
    )


class BranchCreate(Mutation):
    class Arguments:
        data = BranchCreateInput(required=True)
        context = ContextInput(required=False)
        background_execution = Boolean(required=False, deprecation_reason="Please use `wait_until_completion` instead")
        wait_until_completion = Boolean(required=False)

    ok = Boolean()
    object = Field(BranchType)
    task = Field(TaskInfo, required=False)

    @classmethod
    @trace.get_tracer(__name__).start_as_current_span("branch_create")
    async def mutate(
        cls,
        root: dict,  # noqa: ARG003
        info: GraphQLResolveInfo,
        data: BranchCreateInput,
        context: ContextInput | None = None,
        background_execution: bool = False,
        wait_until_completion: bool = True,
    ) -> Self:
        origin_branch = data.get("origin_branch")
        if origin_branch is not None and origin_branch != registry.default_branch:
            raise ValidationError(f"origin_branch must be '{registry.default_branch}'")
        if data.get("branched_from") is not None:
            raise ValidationError(
                "branched_from input is deprecated and cannot be set, it will be the create time of the branch."
            )

        graphql_context: GraphqlContext = info.context
        task: dict | None = None

        model = BranchCreateModel(**{key: value for key, value in data.items() if value is not None})
        await apply_external_context(graphql_context=graphql_context, context_input=context)

        try:
            await Branch.get_by_name(db=graphql_context.db, name=model.name)
            raise ValidationError(f"The branch {model.name} already exists")
        except BranchNotFoundError:
            pass

        # The workflow checks again under a lock; this check gives the error before a workflow is submitted.
        await BranchStatusChecker(
            db=graphql_context.db, merge_write_blocker=MergeWriteBlocker(cache=graphql_context.active_service.cache)
        ).check_branch_creation(branch_name=model.name)

        if background_execution or not wait_until_completion:
            workflow = await graphql_context.active_service.workflow.submit_workflow(
                workflow=BRANCH_CREATE,
                context=graphql_context.get_context(),
                parameters={"model": model},
            )
            task = {"id": workflow.id}
            return cls(ok=True, task=task)

        await graphql_context.active_service.workflow.execute_workflow(
            workflow=BRANCH_CREATE,
            context=graphql_context.get_context(),
            parameters={"model": model},
            priority=WorkflowPriority.HIGH,
        )

        # Retrieve created branch
        obj = await Branch.get_by_name(db=graphql_context.db, name=model.name)
        fields = extract_graphql_fields(info=info)
        return cls(
            object=await obj.to_graphql_flat(fields=fields.get("object", {})),
            ok=True,
            task=task,
        )


class BranchNameInput(InputObjectType):
    name = String(required=False)


class BranchDeleteInput(InputObjectType):
    name = String(required=False)
    delete_from_git = Boolean(required=False, default_value=False)


class BranchUpdateInput(InputObjectType):
    name = String(required=True)
    description = String(required=False)
    is_isolated = InputField(Boolean(required=False), deprecation_reason="Non isolated mode is not supported anymore")


class BranchDelete(Mutation):
    class Arguments:
        data = BranchDeleteInput(required=True)
        context = ContextInput(required=False)
        wait_until_completion = Boolean(required=False)

    ok = Boolean()
    task = Field(TaskInfo, required=False)

    @classmethod
    async def mutate(
        cls,
        root: dict,  # noqa: ARG003
        info: GraphQLResolveInfo,
        data: BranchDeleteInput,
        context: ContextInput | None = None,
        wait_until_completion: bool = True,
    ) -> Self:
        graphql_context: GraphqlContext = info.context
        # ignore_deleting=False so a delete that failed part way through can be retried
        obj = await Branch.get_by_name(db=graphql_context.db, name=str(data.name), ignore_deleting=False)

        # A branch left in MERGE_FAILED by a died merge must not be deleted until an administrator has
        # recovered it.
        if obj.status == BranchStatus.MERGE_FAILED:
            raise MergeRecoveryRequiredError(
                identifier=obj.name, message=MERGE_RECOVERY_REQUIRED_MESSAGE, merging_branch=obj.name
            )

        # Branch deletes are exempt from the merge write gate, but must verify that the branch being deleted is
        # not the one being merged
        merge_write_blocker = MergeWriteBlocker(cache=graphql_context.active_service.cache)
        await BranchStatusChecker(db=graphql_context.db, merge_write_blocker=merge_write_blocker).check_merging_status(
            branch=obj
        )

        # Deleting the branch would delete the only record of an unfinished apply, which its recovery needs.
        service = graphql_context.active_service
        await build_staged_apply_gate(
            db=graphql_context.db, cache=service.cache, worker_liveness=service.component
        ).refuse_unfinished_apply(branch_name=obj.name)

        # The deletion would remove edges of the branch that a running rebase, or the end of a stopped one, writes.
        await build_rebase_gate(cache=service.cache, worker_liveness=service.component).refuse_deletion(branch=obj)

        await apply_external_context(graphql_context=graphql_context, context_input=context)

        parameters = {
            "branch": obj.name,
            "delete_from_git": bool(data.delete_from_git),
        }
        active_proposed_changes = await NodeManager.query(
            db=graphql_context.db,
            schema=CoreProposedChange,
            filters={
                "source_branch__value": obj.name,
                "state__value": ProposedChangeState.OPEN.value,
            },
        )
        if active_proposed_changes:
            parameters["proposed_change_id"] = active_proposed_changes[0].id
        if obj.created_by != graphql_context.active_account_session.account_id:
            graphql_context.active_permissions.raise_for_permission(
                permission=GlobalPermission(
                    action=GlobalPermissions.DELETE_BRANCH.value,
                    decision=PermissionDecision.ALLOW_ALL.value,
                )
            )

        if wait_until_completion:
            await graphql_context.active_service.workflow.execute_workflow(
                workflow=BRANCH_DELETE,
                context=graphql_context.get_context(),
                parameters=parameters,
                priority=WorkflowPriority.HIGH,
            )
            return cls(ok=True)

        workflow = await graphql_context.active_service.workflow.submit_workflow(
            workflow=BRANCH_DELETE,
            context=graphql_context.get_context(),
            parameters=parameters,
        )
        return cls(ok=True, task={"id": str(workflow.id)})


class BranchUpdate(Mutation):
    class Arguments:
        data = BranchUpdateInput(required=True)
        context = ContextInput(required=False)

    ok = Boolean()

    @classmethod
    @retry_db_transaction(name="branch_update")
    async def mutate(
        cls,
        root: dict,  # noqa: ARG003
        info: GraphQLResolveInfo,
        data: BranchNameInput,
        context: ContextInput | None = None,
    ) -> Self:
        graphql_context: GraphqlContext = info.context

        obj = await Branch.get_by_name(db=graphql_context.db, name=data["name"])
        await apply_external_context(graphql_context=graphql_context, context_input=context)

        to_extract = ["description"]
        for field_name in to_extract:
            if field_name in data and data.get(field_name) is not None:
                setattr(obj, field_name, data[field_name])

        async with graphql_context.db.start_transaction() as db:
            await obj.save(db=db, user_id=graphql_context.active_account_session.account_id)

        # Update the registry after the txn commits, so it cannot diverge from the db on failure
        registry.refresh_cached_branch(obj)

        return cls(ok=True)


class BranchRebase(Mutation):
    class Arguments:
        data = BranchNameInput(required=True)
        context = ContextInput(required=False)
        wait_until_completion = Boolean(required=False)

    ok = Boolean()
    object = Field(BranchType)
    task = Field(TaskInfo, required=False)

    @classmethod
    async def mutate(
        cls,
        root: dict,  # noqa: ARG003
        info: GraphQLResolveInfo,
        data: BranchNameInput,
        context: ContextInput | None = None,
        wait_until_completion: bool = True,
    ) -> Self:
        graphql_context: GraphqlContext = info.context

        obj = await Branch.get_by_name(db=graphql_context.db, name=str(data.name))
        if obj.status == BranchStatus.MERGED:
            raise ValidationError(f"Branch '{obj.name}' has been merged and is read-only. Rebase is not allowed.")
        if obj.status == BranchStatus.MERGING:
            raise ValidationError(f"Branch '{obj.name}' is currently being merged. Rebase is not allowed.")
        service = graphql_context.active_service
        # The recovery of an apply rolls back the edges that hold the time of the apply, and a rebase moves or deletes those edges.
        await build_staged_apply_gate(
            db=graphql_context.db, cache=service.cache, worker_liveness=service.component
        ).refuse_unfinished_apply(branch_name=obj.name)
        await build_rebase_gate(cache=service.cache, worker_liveness=service.component).refuse_rebase(branch=obj)
        await build_repository_import_guard(db=graphql_context.db).refuse_rebase(branch=obj)
        await apply_external_context(graphql_context=graphql_context, context_input=context)
        task: dict | None = None

        if wait_until_completion:
            await graphql_context.active_service.workflow.execute_workflow(
                workflow=BRANCH_REBASE,
                context=graphql_context.get_context(),
                parameters={"branch": obj.name},
                priority=WorkflowPriority.HIGH,
            )

            # Pull the latest information about the branch from the database directly
            obj = await Branch.get_by_name(db=graphql_context.db, name=str(data.name))
        else:
            workflow = await graphql_context.active_service.workflow.submit_workflow(
                workflow=BRANCH_REBASE,
                context=graphql_context.get_context(),
                parameters={"branch": obj.name},
            )
            task = {"id": workflow.id}

        fields = extract_graphql_fields(info=info)
        ok = True

        return cls(object=await obj.to_graphql_flat(fields=fields.get("object", {})), ok=ok, task=task)


class BranchValidate(Mutation):
    class Arguments:
        data = BranchNameInput(required=True)
        context = ContextInput(required=False)
        wait_until_completion = Boolean(required=False)

    ok = Boolean()
    object = Field(BranchType)
    task = Field(TaskInfo, required=False)

    @classmethod
    @retry_db_transaction(name="branch_validate")
    async def mutate(
        cls,
        root: dict,  # noqa: ARG003
        info: GraphQLResolveInfo,
        data: BranchNameInput,
        context: ContextInput | None = None,
        wait_until_completion: bool = True,
    ) -> Self:
        graphql_context: GraphqlContext = info.context

        obj = await Branch.get_by_name(db=graphql_context.db, name=str(data.name))
        await apply_external_context(graphql_context=graphql_context, context_input=context)
        task: dict | None = None
        ok = True

        if wait_until_completion:
            await graphql_context.active_service.workflow.execute_workflow(
                workflow=BRANCH_VALIDATE,
                context=graphql_context.get_context(),
                parameters={"branch": obj.name},
                priority=WorkflowPriority.HIGH,
            )
        else:
            workflow = await graphql_context.active_service.workflow.submit_workflow(
                workflow=BRANCH_VALIDATE,
                context=graphql_context.get_context(),
                parameters={"branch": obj.name},
            )
            task = {"id": workflow.id}

        fields = extract_graphql_fields(info=info)

        return cls(object=await obj.to_graphql_flat(fields=fields.get("object", {})), ok=ok, task=task)


class BranchMerge(Mutation):
    class Arguments:
        data = BranchNameInput(required=True)
        context = ContextInput(required=False)
        wait_until_completion = Boolean(required=False)

    ok = Boolean()
    object = Field(BranchType)
    task = Field(TaskInfo, required=False)

    @classmethod
    async def mutate(
        cls,
        root: dict,  # noqa: ARG003
        info: GraphQLResolveInfo,
        data: BranchNameInput,
        context: ContextInput | None = None,
        wait_until_completion: bool = True,
    ) -> Self:
        branch_name = data["name"]
        task: dict | None = None
        graphql_context: GraphqlContext = info.context
        await apply_external_context(graphql_context=graphql_context, context_input=context)

        await verify_branch_merge_mutation_allowed(
            db=graphql_context.db, account_session=graphql_context.active_account_session
        )

        obj = await Branch.get_by_name(db=graphql_context.db, name=branch_name)
        if obj.is_default:
            raise ValidationError(f"Unable to merge the branch '{branch_name}' into itself")
        if obj.status == BranchStatus.NEED_UPGRADE_REBASE:
            raise ValidationError(f"Cannot merge branch '{branch_name}' with status '{obj.status.name}'")
        if obj.status == BranchStatus.MERGED:
            raise ValidationError(f"Branch '{branch_name}' has already been merged")
        if obj.status == BranchStatus.MERGING:
            raise ValidationError(f"Branch '{branch_name}' is currently being merged")
        RebaseGate.refuse_merge_request(branch=obj)
        await build_staged_schema_change_guard(db=graphql_context.db).refuse_branch_merge(branch=branch_name)

        if wait_until_completion:
            await graphql_context.active_service.workflow.execute_workflow(
                workflow=BRANCH_MERGE_MUTATION,
                context=graphql_context.get_context(),
                parameters={"branch": branch_name},
                priority=WorkflowPriority.HIGH,
            )
        else:
            workflow = await graphql_context.active_service.workflow.submit_workflow(
                workflow=BRANCH_MERGE_MUTATION,
                context=graphql_context.get_context(),
                parameters={"branch": branch_name},
            )
            task = {"id": workflow.id}

        fields = extract_graphql_fields(info=info)

        graphql_object = None
        if "object" in fields:
            try:
                # ignore_deleting=False so a branch that auto-delete has moved to DELETING is still returned
                obj = await Branch.get_by_name(db=graphql_context.db, name=branch_name, ignore_deleting=False)
            except BranchNotFoundError:
                # The merge succeeded and auto-delete has already removed the branch, so report deletion in progress rather than failing.
                obj.status = BranchStatus.DELETING
            graphql_object = await obj.to_graphql_flat(fields=fields.get("object", {}))

        return cls(object=graphql_object, ok=True, task=task)
