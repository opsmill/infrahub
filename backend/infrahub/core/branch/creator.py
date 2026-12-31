from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pydantic

from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.merge.write_blocker import MERGE_BRANCH_CREATE_LOCK_NAME
from infrahub.events.branch_action import BranchCreatedEvent
from infrahub.events.models import EventMeta
from infrahub.exceptions import BranchNotFoundError, ValidationError
from infrahub.workflows.catalogue import GIT_REPOSITORIES_CREATE_BRANCH

if TYPE_CHECKING:
    from infrahub.branch.status_checker import BranchStatusChecker
    from infrahub.context import InfrahubContext
    from infrahub.database import InfrahubDatabase
    from infrahub.graphql.mutations.models import BranchCreateModel
    from infrahub.lock import InfrahubLockRegistry
    from infrahub.services.adapters.event import InfrahubEventService
    from infrahub.services.adapters.workflow import InfrahubWorkflow
    from infrahub.services.component import InfrahubComponent


async def check_branch_name_is_free(db: InfrahubDatabase, name: str) -> None:
    """Refuse a name that a branch still holds, which includes a branch whose deletion is running or has failed.

    Raises:
        ValidationError: When a branch holds the name.

    """
    try:
        # A deletion removes its data by branch name, so it would also remove the data of a new branch of that name.
        branch = await Branch.get_by_name(db=db, name=name, ignore_deleting=False)
    except BranchNotFoundError:
        return

    if branch.status != BranchStatus.DELETING:
        raise ValidationError(f"The branch {name} already exists")
    raise ValidationError(
        f"The branch {name} already exists and is still being deleted. "
        f"Create it again when the task 'Delete branch {name}' has completed. "
        "If that task failed, delete the branch again first, for example with `infrahubctl branch delete`."
    )


class BranchCreator:
    def __init__(
        self,
        db: InfrahubDatabase,
        lock_registry: InfrahubLockRegistry,
        component: InfrahubComponent,
        event_service: InfrahubEventService,
        workflow: InfrahubWorkflow,
        branch_status_checker: BranchStatusChecker,
    ) -> None:
        self.db = db
        self.lock_registry = lock_registry
        self.component = component
        self.event_service = event_service
        self.workflow = workflow
        self.branch_status_checker = branch_status_checker

    async def create(self, model: BranchCreateModel, context: InfrahubContext) -> None:
        """Create the branch, unless a merge refuses it.

        Raises:
            ValidationError: When the branch already exists, or a field of the model is not valid.
            MergeInProgressError: When a merge that applies schema changes is in progress, or when it is not known
                whether the merge in progress applies schema changes.
            MergeRecoveryRequiredError: When a merge failed and is not recovered.

        """
        await check_branch_name_is_free(db=self.db, name=model.name)

        data_dict: dict[str, Any] = dict(model)
        data_dict.pop("is_isolated", None)

        try:
            obj = Branch(**data_dict)
        except pydantic.ValidationError as exc:
            error_msgs = [f"invalid field {error['loc'][0]}: {error['msg']}" for error in exc.errors()]
            raise ValidationError("\n".join(error_msgs)) from exc

        # A merge takes this lock exclusively to set its write block, so none starts between the check and the write
        # of the branch, while creations share it.
        async with self.lock_registry.get_shared(name=MERGE_BRANCH_CREATE_LOCK_NAME).shared():
            await self.branch_status_checker.check_branch_creation(branch_name=model.name)

            # distributed lock to prevent creating multiple branches with the same name
            async with self.lock_registry.get(name=model.name, namespace="branch_create", local=False):
                # Re-check existence under the lock to prevent TOCTOU race
                await check_branch_name_is_free(db=self.db, name=model.name)

                async with self.lock_registry.local_schema_lock():
                    # Copy the schema from the origin branch and set the hash and the schema_changed_at value
                    origin_schema = registry.schema.get_schema_branch(name=obj.origin_branch)
                    new_schema = origin_schema.duplicate(name=obj.name)
                    registry.schema.set_schema_branch(name=obj.name, schema=new_schema)
                    obj.update_schema_hash()
                    await obj.save(db=self.db, user_id=context.account.account_id)

                    # Add Branch to registry
                    registry.branch[obj.name] = obj
                    await self.component.refresh_schema_hash(branches=[obj.name])

        event_context = context.to_event_context()
        event = BranchCreatedEvent(
            branch_name=obj.name,
            branch_id=str(obj.uuid),
            sync_with_git=obj.sync_with_git,
            meta=EventMeta.from_context(context=event_context, branch=registry.get_global_branch()),
        )
        await self.event_service.send(event=event)

        if obj.sync_with_git:
            await self.workflow.submit_workflow(
                workflow=GIT_REPOSITORIES_CREATE_BRANCH,
                context=context,
                parameters={"branch": obj.name, "branch_id": str(obj.uuid)},
            )
