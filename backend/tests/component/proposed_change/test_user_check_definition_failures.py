"""What the run of one check definition in a proposed change leaves behind when it cannot start its member checks."""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.checks.instances import CheckInstanceDefinition
from infrahub.checks.members import CheckMemberLoader, TargetGroupNotFoundError
from infrahub.checks.models import CheckDefinitionModel
from infrahub.checks.repository import RepositoryWithoutCommitError
from infrahub.context import BranchContext, InfrahubContext
from infrahub.core.constants import InfrahubKind, ValidatorConclusion, ValidatorState
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.protocols import CoreUserValidator
from infrahub.core.registry import registry
from infrahub.message_bus.types import ProposedChangeBranchDiff
from infrahub.proposed_change.branch_diff import set_diff_summary_cache
from infrahub.proposed_change.models import RequestUserCheckDefinitionCheck
from infrahub.proposed_change.tasks import validate_user_check_definition
from infrahub.workflows.catalogue import GIT_REPOSITORY_USER_CHECK_RUN
from tests.component.checks._base import CheckInstanceStoreTestBase, build_store

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub_sdk import InfrahubClient
    from infrahub_sdk.node import InfrahubNode

    from infrahub.checks.members import GroupMember
    from infrahub.core.branch import Branch
    from infrahub.core.protocols import CoreAccount
    from infrahub.database import InfrahubDatabase
    from tests.adapters.cache import MemoryCache
    from tests.adapters.workflow import WorkflowRecorder

TAG_QUERY = "query TagNames { TestingTag { edges { node { name { value } } } } }"


class TestUserCheckDefinitionFailures(CheckInstanceStoreTestBase):
    @pytest.fixture(scope="class")
    async def failure_dataset(
        self, db: InfrahubDatabase, default_branch: Branch, dataset: dict[str, Any]
    ) -> dict[str, Any]:
        """A query, a target group of every tag and a repository without a commit."""
        query = await Node.init(db=db, schema=InfrahubKind.GRAPHQLQUERY)
        await query.new(db=db, name="failure-tag-names", query=TAG_QUERY)
        await query.save(db=db)
        group = await Node.init(db=db, schema=InfrahubKind.STANDARDGROUP)
        await group.new(db=db, name="failure-targets", members=list(dataset["tags"].values()))
        await group.save(db=db)
        repository = await Node.init(db=db, schema=InfrahubKind.READONLYREPOSITORY)
        await repository.new(db=db, name="no-commit", ref=default_branch.name, location="location02")
        await repository.save(db=db)
        return {"query": query, "group": group, "repository_without_commit": repository}

    @pytest.fixture
    def context(self, default_branch: Branch, admin_account: CoreAccount) -> InfrahubContext:
        return InfrahubContext(
            branch=BranchContext(name=default_branch.name),
            account=AccountSession(account_id=admin_account.id, auth_type=AuthType.API),
        )

    @staticmethod
    async def build_request(
        db: InfrahubDatabase,
        default_branch: Branch,
        memory_cache: MemoryCache,
        failure_dataset: dict[str, Any],
        name: str,
        repository: Node,
        group_id: str | None = None,
    ) -> RequestUserCheckDefinitionCheck:
        """Create a check definition, then a branch named after it and a proposed change from it, and return the request."""
        definition = await Node.init(db=db, schema=InfrahubKind.CHECKDEFINITION)
        await definition.new(
            db=db,
            name=name,
            file_path="checks/check.py",
            class_name="Check",
            repository=repository,
            query=failure_dataset["query"],
            targets=failure_dataset["group"],
        )
        await definition.save(db=db)
        await create_branch(db=db, branch_name=name)
        proposed_change = await Node.init(db=db, schema=InfrahubKind.PROPOSEDCHANGE)
        await proposed_change.new(db=db, name=name, source_branch=name, destination_branch=default_branch.name)
        await proposed_change.save(db=db)
        pipeline_id = uuid.uuid4()
        await set_diff_summary_cache(pipeline_id=pipeline_id, diff_summary=[], cache=memory_cache)
        return RequestUserCheckDefinitionCheck(
            proposed_change=proposed_change.id,
            source_branch=name,
            source_branch_sync_with_git=False,
            destination_branch=default_branch.name,
            branch_diff=ProposedChangeBranchDiff(pipeline_id=pipeline_id),
            check_definition=CheckDefinitionModel(
                definition_id=definition.id,
                definition_name=name,
                query_id=failure_dataset["query"].id,
                query_name="failure-tag-names",
                query_payload=TAG_QUERY,
                repository_id=repository.id,
                group_id=group_id or failure_dataset["group"].id,
                file_path="checks/check.py",
                class_name="Check",
                timeout=10,
            ),
            selection_reasons=[],
        )

    async def test_a_repository_without_a_commit_raises_and_starts_no_member_check(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        memory_cache: MemoryCache,
        failure_dataset: dict[str, Any],
        workflow_recorder: WorkflowRecorder,
        context: InfrahubContext,
    ) -> None:
        model = await self.build_request(
            db=db,
            default_branch=default_branch,
            memory_cache=memory_cache,
            failure_dataset=failure_dataset,
            name="without-commit",
            repository=failure_dataset["repository_without_commit"],
        )
        workflow_recorder.reset()

        with pytest.raises(
            RepositoryWithoutCommitError, match=r"^The repository no-commit has no commit on branch without-commit$"
        ):
            await validate_user_check_definition(model=model, context=context)

        assert workflow_recorder.get_execute_calls_for(GIT_REPOSITORY_USER_CHECK_RUN) == []

    async def test_a_failure_after_the_validator_started_completes_it_as_failed(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        memory_cache: MemoryCache,
        failure_dataset: dict[str, Any],
        context: InfrahubContext,
    ) -> None:
        model = await self.build_request(
            db=db,
            default_branch=default_branch,
            memory_cache=memory_cache,
            failure_dataset=failure_dataset,
            name="failed-after-start",
            repository=failure_dataset["repository_without_commit"],
        )

        with pytest.raises(RepositoryWithoutCommitError):
            await validate_user_check_definition(model=model, context=context)

        validators = await NodeManager.query(
            db=db, schema=CoreUserValidator, filters={"proposed_change__ids": [model.proposed_change]}
        )
        assert [
            (validator.state.value.value, validator.conclusion.value.value, bool(validator.completed_at.value))
            for validator in validators
        ] == [(ValidatorState.COMPLETED.value, ValidatorConclusion.FAILURE.value, True)]

    async def test_a_missing_target_group_raises_and_fails_the_validator_but_keeps_its_results(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        memory_cache: MemoryCache,
        dataset: dict[str, Any],
        failure_dataset: dict[str, Any],
        context: InfrahubContext,
    ) -> None:
        missing_group_id = str(uuid.uuid4())
        model = await self.build_request(
            db=db,
            default_branch=default_branch,
            memory_cache=memory_cache,
            failure_dataset=failure_dataset,
            name="group-missing",
            repository=dataset["repository"],
            group_id=missing_group_id,
        )
        validator = await Node.init(db=db, schema=InfrahubKind.USERVALIDATOR)
        await validator.new(
            db=db,
            label="Check: group-missing",
            proposed_change=model.proposed_change,
            repository=dataset["repository"],
            check_definition=model.check_definition.definition_id,
        )
        await validator.save(db=db)
        result = await Node.init(db=db, schema=InfrahubKind.STANDARDCHECK)
        await result.new(
            db=db,
            name="red",
            origin=dataset["repository"].id,
            kind="CheckDefinition",
            validator=validator,
            conclusion="failure",
            severity="critical",
        )
        await result.save(db=db)

        with pytest.raises(
            TargetGroupNotFoundError,
            match=rf"^The target group {missing_group_id} does not exist on branch group-missing$",
        ):
            await validate_user_check_definition(model=model, context=context)

        validators = await NodeManager.query(
            db=db, schema=CoreUserValidator, filters={"proposed_change__ids": [model.proposed_change]}
        )
        results = await NodeManager.query(
            db=db, schema=InfrahubKind.STANDARDCHECK, filters={"validator__ids": [validator.id]}
        )
        assert [
            (node.id, node.state.value.value, node.conclusion.value.value, bool(node.completed_at.value))
            for node in validators
        ] == [(validator.id, ValidatorState.COMPLETED.value, ValidatorConclusion.FAILURE.value, True)]
        assert [node.id for node in results] == [result.id]

    async def test_a_missing_target_group_without_a_validator_creates_a_failed_one(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        memory_cache: MemoryCache,
        dataset: dict[str, Any],
        failure_dataset: dict[str, Any],
        workflow_recorder: WorkflowRecorder,
        context: InfrahubContext,
    ) -> None:
        model = await self.build_request(
            db=db,
            default_branch=default_branch,
            memory_cache=memory_cache,
            failure_dataset=failure_dataset,
            name="group-missing-first-run",
            repository=dataset["repository"],
            group_id=str(uuid.uuid4()),
        )
        workflow_recorder.reset()

        with pytest.raises(TargetGroupNotFoundError):
            await validate_user_check_definition(model=model, context=context)

        validators = await NodeManager.query(
            db=db, schema=CoreUserValidator, filters={"proposed_change__ids": [model.proposed_change]}
        )
        assert [
            (validator.state.value.value, validator.conclusion.value.value, bool(validator.completed_at.value))
            for validator in validators
        ] == [(ValidatorState.COMPLETED.value, ValidatorConclusion.FAILURE.value, True)]
        assert workflow_recorder.get_execute_calls_for(GIT_REPOSITORY_USER_CHECK_RUN) == []

    async def test_a_member_whose_node_cannot_be_loaded_runs_no_check_and_loses_its_earlier_result(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        memory_cache: MemoryCache,
        client: InfrahubClient,
        dataset: dict[str, Any],
        failure_dataset: dict[str, Any],
        workflow_recorder: WorkflowRecorder,
        context: InfrahubContext,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        name = "member-not-loaded"
        model = await self.build_request(
            db=db,
            default_branch=default_branch,
            memory_cache=memory_cache,
            failure_dataset=failure_dataset,
            name=name,
            repository=dataset["repository"],
        )
        blue_id = dataset["tags"]["blue"].id
        branch = await registry.get_branch(db=db, branch=name)
        written = await build_store(client=client, branch=branch).write(
            definition=CheckInstanceDefinition(
                definition_id=model.check_definition.definition_id, definition_name=name, targeted=True
            ),
            members=self.members(dataset, "blue"),
            current_member_ids=None,
        )
        validator = await Node.init(db=db, schema=InfrahubKind.USERVALIDATOR)
        await validator.new(
            db=db,
            label=f"Check: {name}",
            proposed_change=model.proposed_change,
            repository=dataset["repository"],
            check_definition=model.check_definition.definition_id,
        )
        await validator.save(db=db)
        result = await Node.init(db=db, schema=InfrahubKind.STANDARDCHECK)
        await result.new(
            db=db,
            name="blue",
            origin=dataset["repository"].id,
            kind="CheckDefinition",
            validator=validator,
            conclusion="failure",
            severity="critical",
            check_instance_id=written.kept[blue_id].instance_id,
        )
        await result.save(db=db)

        load_member_nodes = CheckMemberLoader.load_member_nodes

        async def load_without_blue(
            loader: CheckMemberLoader, *, members: Sequence[GroupMember], parameters: Any
        ) -> dict[str, InfrahubNode]:
            nodes = await load_member_nodes(loader, members=members, parameters=parameters)
            return {member_id: node for member_id, node in nodes.items() if member_id != blue_id}

        monkeypatch.setattr(CheckMemberLoader, "load_member_nodes", load_without_blue)
        workflow_recorder.reset()

        await validate_user_check_definition(model=model, context=context)

        runs = [
            call["parameters"]["model"]
            for call in workflow_recorder.get_execute_calls_for(GIT_REPOSITORY_USER_CHECK_RUN)
        ]
        results = await NodeManager.query(
            db=db, schema=InfrahubKind.STANDARDCHECK, filters={"validator__ids": [validator.id]}
        )
        assert sorted(run.name for run in runs) == ["green", "red"]
        assert results == []
