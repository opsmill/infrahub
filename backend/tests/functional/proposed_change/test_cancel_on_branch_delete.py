from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING
from uuid import uuid4

import pytest
from prefect import get_client as get_prefect_client
from prefect.client.schemas.filters import FlowFilter, FlowFilterName
from prefect.client.schemas.objects import StateType
from prefect.flow_engine import run_flow_async
from tests.helpers.task_manager import setup_task_manager_once
from tests.helpers.test_app import TestInfrahubApp
from tests.helpers.workflow_override import override_workflow

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.context import InfrahubContext
from infrahub.core.branch.data_deleter import BranchDataDeleter
from infrahub.core.branch.tasks import delete_branch, merge_branch
from infrahub.core.constants import InfrahubKind
from infrahub.core.initialization import create_branch
from infrahub.core.schema_change.factory import build_schema_change_repository
from infrahub.core.timestamp import current_timestamp
from infrahub.proposed_change.tasks import cancel_proposed_changes_branch
from infrahub.services.adapters.workflow.worker import WorkflowWorkerExecution
from infrahub.tls.registry import TlsContextRegistry
from infrahub.workflows.catalogue import BRANCH_CANCEL_PROPOSED_CHANGES

if TYPE_CHECKING:
    from fast_depends import Provider
    from infrahub_sdk import InfrahubClient
    from infrahub_sdk.node import InfrahubNode

    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase


@dataclass
class CancelRunTagCase:
    name: str
    branch_is_deleted: bool
    has_proposed_change: bool
    branch_tag: str


CANCEL_RUN_TAG_CASES = [
    CancelRunTagCase(
        name="deletion", branch_is_deleted=True, has_proposed_change=False, branch_tag="infrahub.app/deleted-branch"
    ),
    CancelRunTagCase(
        name="deletion_with_a_proposed_change",
        branch_is_deleted=True,
        has_proposed_change=True,
        branch_tag="infrahub.app/deleted-branch",
    ),
    CancelRunTagCase(
        name="merge_with_a_proposed_change",
        branch_is_deleted=False,
        has_proposed_change=True,
        branch_tag="infrahub.app/branch",
    ),
]


async def _open_proposed_change(client: InfrahubClient, branch_name: str, name: str) -> InfrahubNode:
    proposed_change = await client.create(
        kind=InfrahubKind.PROPOSEDCHANGE,
        data={"source_branch": branch_name, "destination_branch": "main", "name": name},
    )
    await proposed_change.save()
    return proposed_change


async def _get_states(client: InfrahubClient, branch_name: str) -> dict[str, str]:
    proposed_changes = await client.filters(kind=InfrahubKind.PROPOSEDCHANGE, source_branch__value=branch_name)
    return {proposed_change.name.value: proposed_change.state.value for proposed_change in proposed_changes}


class TestCancelProposedChangesOfDeletedBranch(TestInfrahubApp):
    async def test_cancels_every_proposed_change_of_the_deleted_branch(
        self, client: InfrahubClient, db: InfrahubDatabase, initialize_registry: None, prefect_test_fixture: None
    ) -> None:
        branch = await create_branch(branch_name="cancel-deleted", db=db)
        await _open_proposed_change(client=client, branch_name=branch.name, name="before the deletion")
        await BranchDataDeleter(
            db=db, batch_size=100, schema_change_records=build_schema_change_repository(db=db)
        ).delete(branch=branch)

        await cancel_proposed_changes_branch(branch_name=branch.name, created_before=current_timestamp())

        assert await _get_states(client=client, branch_name=branch.name) == {"before the deletion": "canceled"}

    async def test_keeps_the_proposed_change_of_a_branch_created_again_with_the_same_name(
        self, client: InfrahubClient, db: InfrahubDatabase, initialize_registry: None, prefect_test_fixture: None
    ) -> None:
        deleted = await create_branch(branch_name="cancel-recreated", db=db)
        await _open_proposed_change(client=client, branch_name=deleted.name, name="before the deletion")
        await BranchDataDeleter(
            db=db, batch_size=100, schema_change_records=build_schema_change_repository(db=db)
        ).delete(branch=deleted)
        deleted_at = current_timestamp()
        await create_branch(branch_name=deleted.name, db=db)

        await cancel_proposed_changes_branch(branch_name=deleted.name, created_before=deleted_at)
        assert await _get_states(client=client, branch_name=deleted.name) == {"before the deletion": "canceled"}

        # Infrahub accepts one open proposed change per branch name, so the first one has to be canceled before this one.
        await _open_proposed_change(client=client, branch_name=deleted.name, name="after the deletion")
        await cancel_proposed_changes_branch(branch_name=deleted.name, created_before=deleted_at)

        assert await _get_states(client=client, branch_name=deleted.name) == {
            "before the deletion": "canceled",
            "after the deletion": "open",
        }


class TestTagsOfTheCancelRun(TestInfrahubApp):
    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in CANCEL_RUN_TAG_CASES])
    async def test_run_keeps_the_branch_tag_given_at_its_submission(
        self,
        case: CancelRunTagCase,
        client: InfrahubClient,
        db: InfrahubDatabase,
        default_branch: Branch,
        initialize_registry: None,
        prefect_test_fixture: None,
        dependency_provider: Provider,
    ) -> None:
        """A run that a deletion submits never has the tag that a new branch with the same name lists its runs by."""
        await setup_task_manager_once()
        branch = await create_branch(branch_name=f"cancel-tags-{case.name}", db=db)
        node_tags = []
        if case.has_proposed_change:
            proposed_change = await _open_proposed_change(client=client, branch_name=branch.name, name=case.name)
            node_tags.append(f"infrahub.app/node/{proposed_change.id}")
        context = InfrahubContext.init(
            branch=default_branch, account=AccountSession(account_id=str(uuid4()), auth_type=AuthType.NONE)
        )

        with override_workflow(
            WorkflowWorkerExecution(tls_registry=TlsContextRegistry()), dependency_provider=dependency_provider
        ):
            if case.branch_is_deleted:
                await delete_branch(branch=branch.name, branch_id=str(branch.uuid), context=context)
            else:
                await merge_branch(branch=branch.name, context=context)
        async with get_prefect_client(sync_client=False) as prefect_client:
            runs = await prefect_client.read_flow_runs(
                flow_filter=FlowFilter(name=FlowFilterName(any_=[BRANCH_CANCEL_PROPOSED_CHANGES.name]))
            )
            [submitted] = [run for run in runs if run.parameters["branch_name"] == branch.name]
            await run_flow_async(cancel_proposed_changes_branch, flow_run=submitted, parameters=submitted.parameters)
            canceled = await prefect_client.read_flow_run(submitted.id)

        assert canceled.state_type == StateType.COMPLETED
        assert sorted(canceled.tags) == sorted(
            ["infrahub.app", "infrahub.app/workflow-type/core", f"{case.branch_tag}/{branch.name}", *node_tags]
        )
        states = await _get_states(client=client, branch_name=branch.name)
        assert states == ({case.name: "canceled"} if case.has_proposed_change else {})
