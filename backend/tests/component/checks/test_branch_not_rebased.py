from __future__ import annotations

import logging
import uuid
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.checks.branch_schema import branch_has_check_instances
from infrahub.context import BranchContext, InfrahubContext
from infrahub.core.constants import InfrahubKind
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.regeneration.models import MemberRunReason, RegenerationReason
from infrahub.core.registry import registry
from infrahub.git.models import UserCheckValidation
from infrahub.message_bus.types import ProposedChangeBranchDiff
from infrahub.proposed_change.branch_diff import set_diff_summary_cache
from infrahub.proposed_change.models import RequestProposedChangeUserChecks
from infrahub.proposed_change.tasks import request_proposed_change_user_checks, validate_user_check_definition
from infrahub.workflows.catalogue import GIT_REPOSITORY_USER_CHECK_RUN, REQUEST_USER_CHECK_DEFINITION_CHECK
from tests.component.checks._branch_schema import schema_without_check_instances

from ._base import TAG_NAMES, CheckInstanceStoreTestBase, read_instances

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from infrahub.core.branch import Branch
    from infrahub.core.protocols import CoreAccount
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase
    from tests.adapters.cache import MemoryCache
    from tests.adapters.workflow import WorkflowRecorder

# Prefect emits run-logger output through this logger.
FLOW_RUN_LOGGER = "prefect.flow_runs"


async def _reload_schema_after_rebase(db: InfrahubDatabase, branch: Branch, default_branch: Branch) -> None:
    """Rebase the branch and register the schema the rebase reloads, which is the default branch schema here."""
    await branch.rebase(db=db)
    registry.schema.set_schema_branch(
        name=branch.name, schema=registry.schema.get_schema_branch(name=default_branch.name).duplicate()
    )
    branch.update_schema_hash()
    await branch.save(db=db)


async def test_a_branch_with_the_schema_from_before_the_update_has_no_check_instances(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
) -> None:
    branch = await create_branch(db=db, branch_name="not-rebased")

    async with schema_without_check_instances(db=db, branch=branch):
        assert branch.schema_differs_from_default_branch is True
        assert await branch_has_check_instances(db=db, branch_name=branch.name) is False
        assert await branch_has_check_instances(db=db, branch_name=default_branch.name) is True


async def test_a_rebased_branch_has_check_instances(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
) -> None:
    branch = await create_branch(db=db, branch_name="rebased")

    async with schema_without_check_instances(db=db, branch=branch):
        assert await branch_has_check_instances(db=db, branch_name=branch.name) is False

        await _reload_schema_after_rebase(db=db, branch=branch, default_branch=default_branch)

        assert branch.schema_differs_from_default_branch is False
        assert await branch_has_check_instances(db=db, branch_name=branch.name) is True


async def test_a_branch_this_process_has_not_loaded_is_loaded_before_the_check(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
) -> None:
    branch = await create_branch(db=db, branch_name="not-loaded")
    del registry.branch[branch.name]
    registry.schema.purge_inactive_branches(active_branches=[default_branch.name])
    assert registry.schema.has_schema_branch(name=branch.name) is False

    assert await branch_has_check_instances(db=db, branch_name=branch.name) is True
    assert registry.schema.has_schema_branch(name=branch.name) is True


TAG_QUERY = "query TagNames { TestingTag { edges { node { name { value } } } } }"
NOT_REBASED_BRANCH = "pc-not-rebased"
STALE_RESULT_NAME = "stale"


class TestProposedChangeOnBranchNotRebased(CheckInstanceStoreTestBase):
    @pytest.fixture(scope="class")
    async def proposed_change_dataset(
        self, db: InfrahubDatabase, default_branch: Branch, dataset: dict[str, Any]
    ) -> AsyncGenerator[dict[str, Any]]:
        """A check definition with a query targeted at every tag, a global one, and a proposed change from a branch that is not rebased."""
        query = await Node.init(db=db, schema=InfrahubKind.GRAPHQLQUERY)
        await query.new(db=db, name="tag-names", query=TAG_QUERY)
        await query.save(db=db)
        group = await Node.init(db=db, schema=InfrahubKind.STANDARDGROUP)
        await group.new(db=db, name="not-rebased-targets", members=list(dataset["tags"].values()))
        await group.save(db=db)
        targeted = await Node.init(db=db, schema=InfrahubKind.CHECKDEFINITION)
        await targeted.new(
            db=db,
            name="targeted",
            file_path="checks/check.py",
            class_name="Check",
            repository=dataset["repository"],
            query=query,
            targets=group,
        )
        await targeted.save(db=db)
        global_check = await Node.init(db=db, schema=InfrahubKind.CHECKDEFINITION)
        await global_check.new(
            db=db,
            name="global",
            file_path="checks/check.py",
            class_name="Check",
            repository=dataset["repository"],
            query=query,
        )
        await global_check.save(db=db)

        branch = await create_branch(db=db, branch_name=NOT_REBASED_BRANCH)
        async with schema_without_check_instances(db=db, branch=branch):
            proposed_change = await Node.init(db=db, schema=InfrahubKind.PROPOSEDCHANGE)
            await proposed_change.new(
                db=db, name="not-rebased", source_branch=branch.name, destination_branch=default_branch.name
            )
            await proposed_change.save(db=db)
            validator = await Node.init(db=db, schema=InfrahubKind.USERVALIDATOR)
            await validator.new(
                db=db,
                label="Check: targeted",
                proposed_change=proposed_change,
                repository=dataset["repository"],
                check_definition=targeted,
            )
            await validator.save(db=db)
            stale = await Node.init(db=db, schema=InfrahubKind.STANDARDCHECK)
            await stale.new(
                db=db,
                name=STALE_RESULT_NAME,
                origin=dataset["repository"].id,
                kind="CheckDefinition",
                validator=validator,
                conclusion="failure",
                severity="critical",
            )
            await stale.save(db=db)
            yield {
                "branch": branch,
                "proposed_change_id": proposed_change.id,
                "targeted_id": targeted.id,
                "global_id": global_check.id,
                "validator_id": validator.id,
                "stale_id": stale.id,
            }

    async def test_every_member_of_every_definition_runs_without_check_instances(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        admin_account: CoreAccount,
        memory_cache: MemoryCache,
        dataset: dict[str, Any],
        proposed_change_dataset: dict[str, Any],
        workflow_recorder: WorkflowRecorder,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        pipeline_id = uuid.uuid4()
        await set_diff_summary_cache(pipeline_id=pipeline_id, diff_summary=[], cache=memory_cache)
        context = InfrahubContext(
            branch=BranchContext(name=default_branch.name),
            account=AccountSession(account_id=admin_account.id, auth_type=AuthType.API),
        )
        model = RequestProposedChangeUserChecks(
            proposed_change=proposed_change_dataset["proposed_change_id"],
            source_branch=NOT_REBASED_BRANCH,
            source_branch_sync_with_git=False,
            destination_branch=default_branch.name,
            branch_diff=ProposedChangeBranchDiff(pipeline_id=pipeline_id),
        )

        with caplog.at_level(logging.INFO, logger=FLOW_RUN_LOGGER):
            await request_proposed_change_user_checks(model=model, context=context)

        requests = [
            call["parameters"]["model"]
            for call in workflow_recorder.get_submit_calls_for(REQUEST_USER_CHECK_DEFINITION_CHECK)
        ]
        assert [request.check_definition.definition_name for request in requests] == ["global", "targeted"]
        assert [[reason.code for reason in request.selection_reasons] for request in requests] == [
            [RegenerationReason.BRANCH_NOT_REBASED],
            [RegenerationReason.BRANCH_NOT_REBASED],
        ]
        assert (
            f"The branch {NOT_REBASED_BRANCH} must be rebased for selective user checks, "
            "so every check definition runs for every member"
        ) in [record.getMessage() for record in caplog.records]

        workflow_recorder.reset()
        targeted_request = requests[1]
        await validate_user_check_definition(model=targeted_request, context=context)

        runs = [
            call["parameters"]["model"]
            for call in workflow_recorder.get_execute_calls_for(GIT_REPOSITORY_USER_CHECK_RUN)
        ]
        assert sorted((run.name, run.check_instance_id, run.run_reason) for run in runs) == [
            (name, None, MemberRunReason.BRANCH_NOT_REBASED) for name in sorted(TAG_NAMES)
        ]
        assert {run.validation for run in runs} == {
            UserCheckValidation(
                proposed_change_id=proposed_change_dataset["proposed_change_id"],
                validator_id=proposed_change_dataset["validator_id"],
            )
        }
        assert (
            await read_instances(db=db, branch=default_branch, definition_id=proposed_change_dataset["targeted_id"])
            == {}
        )
        results = await NodeManager.query(
            db=db,
            schema=InfrahubKind.STANDARDCHECK,
            filters={"validator__ids": [proposed_change_dataset["validator_id"]]},
        )
        assert [result.id for result in results] == [proposed_change_dataset["stale_id"]]
