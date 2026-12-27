"""A run of one user validator in a proposed change that the user limits to a validator, to results, or to failures."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.checks.instances import CheckInstanceDefinition
from infrahub.checks.members import CheckMemberLoader
from infrahub.checks.models import CheckDefinitionModel
from infrahub.context import BranchContext, InfrahubContext
from infrahub.core.constants import InfrahubKind, ValidatorConclusion, ValidatorState
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.protocols import CoreStandardCheck, CoreUserValidator
from infrahub.core.regeneration.models import MemberRunReason
from infrahub.core.registry import registry
from infrahub.exceptions import ValidationError
from infrahub.message_bus.types import ProposedChangeBranchDiff
from infrahub.proposed_change.branch_diff import set_diff_summary_cache
from infrahub.proposed_change.constants import ProposedChangeState
from infrahub.proposed_change.models import (
    RequestProposedChangeUserChecks,
    RequestUserCheckDefinitionCheck,
    RequestUserCheckValidatorDeletion,
    UserCheckScope,
)
from infrahub.proposed_change.tasks import request_proposed_change_user_checks, validate_user_check_definition
from infrahub.workflows.catalogue import GIT_REPOSITORY_USER_CHECK_RUN, REQUEST_USER_CHECK_DEFINITION_CHECK
from tests.adapters.workflow import WorkflowRecorder
from tests.component.checks._base import CheckInstanceStoreTestBase, build_store
from tests.helpers.workflow_override import override_workflow

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Sequence

    from fast_depends import Provider
    from infrahub_sdk import InfrahubClient
    from infrahub_sdk.node import InfrahubNode

    from infrahub.checks.members import GroupMember
    from infrahub.core.branch import Branch
    from infrahub.core.protocols import CoreAccount
    from infrahub.database import InfrahubDatabase
    from infrahub.events.models import EventContext
    from infrahub.services import InfrahubServices
    from infrahub.workflows.constants import WorkflowPriority
    from infrahub.workflows.models import WorkflowDefinition
    from tests.adapters.cache import MemoryCache

TAG_QUERY = "query TagNames { TestingTag { edges { node { name { value } } } } }"
MEMBER_NAMES = ("red", "green", "blue")
FAILURE = ValidatorConclusion.FAILURE.value
SUCCESS = ValidatorConclusion.SUCCESS.value
UNKNOWN = ValidatorConclusion.UNKNOWN.value


class MemberOutcomeWorkflow(WorkflowRecorder):
    """Record the member checks and answer each with the outcome set for its member, success by default."""

    def __init__(self) -> None:
        super().__init__()
        self.outcomes: dict[str, ValidatorConclusion | Exception] = {}

    async def execute_workflow(
        self,
        workflow: WorkflowDefinition,
        expected_return: type | None = None,
        context: InfrahubContext | EventContext | None = None,
        parameters: dict[str, Any] | None = None,
        tags: list[str] | None = None,
        priority: WorkflowPriority | None = None,
    ) -> Any:
        result = await super().execute_workflow(
            workflow=workflow,
            expected_return=expected_return,
            context=context,
            parameters=parameters,
            tags=tags,
            priority=priority,
        )
        if workflow != GIT_REPOSITORY_USER_CHECK_RUN:
            return result
        assert parameters is not None
        outcome = self.outcomes.get(parameters["model"].name, ValidatorConclusion.SUCCESS)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    def member_runs(self) -> list[Any]:
        return [call["parameters"]["model"] for call in self.get_execute_calls_for(GIT_REPOSITORY_USER_CHECK_RUN)]


@dataclass(frozen=True)
class SeededValidator:
    """A completed user validator of a check definition with a result for some of its members."""

    model: RequestUserCheckDefinitionCheck
    validator_id: str
    result_ids: dict[str, str]
    """The ID of the result of each member that has one, by member name."""

    instance_ids: dict[str, str]
    stale_result_id: str | None


@dataclass(frozen=True)
class ValidatorSnapshot:
    validator_ids: list[str]
    state: str
    conclusion: str
    results: dict[str, tuple[str, str | None]]
    """The conclusion and the check instance of each result, by result ID."""


class TestScopedUserCheckRun(CheckInstanceStoreTestBase):
    @pytest.fixture(scope="class", autouse=True)
    async def workflow_recorder(
        self, service: InfrahubServices, dependency_provider: Provider
    ) -> AsyncGenerator[MemberOutcomeWorkflow]:
        with override_workflow(MemberOutcomeWorkflow(), dependency_provider=dependency_provider) as recorder:
            yield recorder

    @pytest.fixture(autouse=True)
    def reset_workflow(self, workflow_recorder: MemberOutcomeWorkflow) -> None:
        workflow_recorder.reset()
        workflow_recorder.outcomes.clear()

    @pytest.fixture(scope="class")
    async def scoped_dataset(
        self, db: InfrahubDatabase, default_branch: Branch, dataset: dict[str, Any]
    ) -> dict[str, Any]:
        """A query and a target group of every tag."""
        query = await Node.init(db=db, schema=InfrahubKind.GRAPHQLQUERY)
        await query.new(db=db, name="scoped-tag-names", query=TAG_QUERY)
        await query.save(db=db)
        group = await Node.init(db=db, schema=InfrahubKind.STANDARDGROUP)
        await group.new(db=db, name="scoped-targets", members=list(dataset["tags"].values()))
        await group.save(db=db)
        return {"query": query, "group": group}

    @pytest.fixture
    def context(self, default_branch: Branch, admin_account: CoreAccount) -> InfrahubContext:
        return InfrahubContext(
            branch=BranchContext(name=default_branch.name),
            account=AccountSession(account_id=admin_account.id, auth_type=AuthType.API),
        )

    @staticmethod
    async def create_definition_model(
        db: InfrahubDatabase, dataset: dict[str, Any], scoped_dataset: dict[str, Any], name: str
    ) -> CheckDefinitionModel:
        definition = await Node.init(db=db, schema=InfrahubKind.CHECKDEFINITION)
        await definition.new(
            db=db,
            name=name,
            file_path="checks/check.py",
            class_name="Check",
            repository=dataset["repository"],
            query=scoped_dataset["query"],
            targets=scoped_dataset["group"],
        )
        await definition.save(db=db)
        return CheckDefinitionModel(
            definition_id=definition.id,
            definition_name=name,
            query_id=scoped_dataset["query"].id,
            query_name="scoped-tag-names",
            query_payload=TAG_QUERY,
            repository_id=dataset["repository"].id,
            group_id=scoped_dataset["group"].id,
            file_path="checks/check.py",
            class_name="Check",
            timeout=10,
        )

    async def seed_validator(
        self,
        *,
        db: InfrahubDatabase,
        client: InfrahubClient,
        dataset: dict[str, Any],
        definition: CheckDefinitionModel,
        proposed_change_id: str,
        branch_name: str,
        results: dict[str, str],
        validator_state: ValidatorState = ValidatorState.COMPLETED,
        validator_conclusion: str = FAILURE,
        stale_result: bool = False,
    ) -> tuple[str, dict[str, str], dict[str, str], str | None]:
        """Create a validator with a result of the given conclusion for each named member, and the members' instances."""
        branch = await registry.get_branch(db=db, branch=branch_name)
        written = await build_store(client=client, branch=branch).write(
            definition=CheckInstanceDefinition(
                definition_id=definition.definition_id, definition_name=definition.definition_name, targeted=True
            ),
            members=self.members(dataset, *MEMBER_NAMES),
            current_member_ids=None,
        )
        instance_ids = {name: written.kept[dataset["tags"][name].id].instance_id for name in MEMBER_NAMES}
        validator = await Node.init(db=db, schema=InfrahubKind.USERVALIDATOR)
        await validator.new(
            db=db,
            label=f"Check: {definition.definition_name}",
            proposed_change=proposed_change_id,
            repository=dataset["repository"],
            check_definition=definition.definition_id,
            state=validator_state.value,
            conclusion=validator_conclusion,
        )
        await validator.save(db=db)
        result_ids: dict[str, str] = {}
        for name, conclusion in results.items():
            result = await Node.init(db=db, schema=InfrahubKind.STANDARDCHECK)
            await result.new(
                db=db,
                name=name,
                origin=dataset["repository"].id,
                kind="CheckDefinition",
                validator=validator,
                conclusion=conclusion,
                severity="info" if conclusion == SUCCESS else "critical",
                check_instance_id=instance_ids[name],
            )
            await result.save(db=db)
            result_ids[name] = result.id
        stale_result_id: str | None = None
        if stale_result:
            stale = await Node.init(db=db, schema=InfrahubKind.STANDARDCHECK)
            await stale.new(
                db=db,
                name="left the group",
                origin=dataset["repository"].id,
                kind="CheckDefinition",
                validator=validator,
                conclusion=FAILURE,
                severity="critical",
                check_instance_id=str(uuid.uuid4()),
            )
            await stale.save(db=db)
            stale_result_id = stale.id
        return validator.id, result_ids, instance_ids, stale_result_id

    async def seed(
        self,
        *,
        db: InfrahubDatabase,
        client: InfrahubClient,
        default_branch: Branch,
        memory_cache: MemoryCache,
        dataset: dict[str, Any],
        scoped_dataset: dict[str, Any],
        name: str,
        results: dict[str, str],
        scope: UserCheckScope | None,
        validator_state: ValidatorState = ValidatorState.COMPLETED,
        validator_conclusion: str = FAILURE,
        stale_result: bool = False,
        proposed_change_state: str = ProposedChangeState.OPEN.value,
    ) -> SeededValidator:
        definition = await self.create_definition_model(
            db=db, dataset=dataset, scoped_dataset=scoped_dataset, name=name
        )
        await create_branch(db=db, branch_name=name)
        proposed_change = await Node.init(db=db, schema=InfrahubKind.PROPOSEDCHANGE)
        await proposed_change.new(
            db=db, name=name, source_branch=name, destination_branch=default_branch.name, state=proposed_change_state
        )
        await proposed_change.save(db=db)
        validator_id, result_ids, instance_ids, stale_result_id = await self.seed_validator(
            db=db,
            client=client,
            dataset=dataset,
            definition=definition,
            proposed_change_id=proposed_change.id,
            branch_name=name,
            results=results,
            validator_state=validator_state,
            validator_conclusion=validator_conclusion,
            stale_result=stale_result,
        )
        pipeline_id = uuid.uuid4()
        await set_diff_summary_cache(pipeline_id=pipeline_id, diff_summary=[], cache=memory_cache)
        model = RequestUserCheckDefinitionCheck(
            proposed_change=proposed_change.id,
            source_branch=name,
            source_branch_sync_with_git=False,
            destination_branch=default_branch.name,
            branch_diff=ProposedChangeBranchDiff(pipeline_id=pipeline_id),
            check_definition=definition,
            selection_reasons=[],
            scope=None
            if scope is None
            else scope.model_copy(update={"validator_id": scope.validator_id or validator_id}),
        )
        return SeededValidator(
            model=model,
            validator_id=validator_id,
            result_ids=result_ids,
            instance_ids=instance_ids,
            stale_result_id=stale_result_id,
        )

    @staticmethod
    async def snapshot(db: InfrahubDatabase, proposed_change_id: str) -> ValidatorSnapshot:
        validators = await NodeManager.query(
            db=db, schema=CoreUserValidator, filters={"proposed_change__ids": [proposed_change_id]}
        )
        results = (
            await NodeManager.query(
                db=db, schema=CoreStandardCheck, filters={"validator__ids": [validator.id for validator in validators]}
            )
            if validators
            else []
        )
        return ValidatorSnapshot(
            validator_ids=sorted(validator.id for validator in validators),
            state=validators[0].state.value.value if validators else "",
            conclusion=validators[0].conclusion.value.value if validators else "",
            results={
                result.id: (result.conclusion.value.value, result.check_instance_id.value or None) for result in results
            },
        )

    async def test_a_run_of_a_validator_runs_its_definition_and_deletes_no_result(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        default_branch: Branch,
        memory_cache: MemoryCache,
        dataset: dict[str, Any],
        scoped_dataset: dict[str, Any],
        workflow_recorder: MemberOutcomeWorkflow,
        context: InfrahubContext,
    ) -> None:
        seeded = await self.seed(
            db=db,
            client=client,
            default_branch=default_branch,
            memory_cache=memory_cache,
            dataset=dataset,
            scoped_dataset=scoped_dataset,
            name="scoped-validator-run",
            results={"red": FAILURE, "green": SUCCESS},
            scope=UserCheckScope(validator_id=""),
            stale_result=True,
        )
        before = await self.snapshot(db=db, proposed_change_id=seeded.model.proposed_change)

        await validate_user_check_definition(model=seeded.model, context=context)

        after = await self.snapshot(db=db, proposed_change_id=seeded.model.proposed_change)
        assert sorted(run.name for run in workflow_recorder.member_runs()) == ["blue", "green", "red"]
        # The result of a member that left the target group is a failed result that this run does not run.
        assert seeded.stale_result_id in after.results
        assert after.validator_ids == before.validator_ids == [seeded.validator_id]
        assert set(after.results) >= set(before.results)
        assert (after.state, after.conclusion) == (ValidatorState.COMPLETED.value, FAILURE)

    async def test_a_full_run_deletes_the_result_that_a_run_of_a_validator_keeps(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        default_branch: Branch,
        memory_cache: MemoryCache,
        dataset: dict[str, Any],
        scoped_dataset: dict[str, Any],
        context: InfrahubContext,
    ) -> None:
        seeded = await self.seed(
            db=db,
            client=client,
            default_branch=default_branch,
            memory_cache=memory_cache,
            dataset=dataset,
            scoped_dataset=scoped_dataset,
            name="full-run-control",
            results={"red": FAILURE, "green": SUCCESS},
            scope=None,
            stale_result=True,
        )

        await validate_user_check_definition(model=seeded.model, context=context)

        after = await self.snapshot(db=db, proposed_change_id=seeded.model.proposed_change)
        assert seeded.stale_result_id not in after.results
        assert (after.state, after.conclusion) == (ValidatorState.COMPLETED.value, SUCCESS)

    async def test_a_run_of_requested_results_runs_only_their_members_and_keeps_the_validator_failed(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        default_branch: Branch,
        memory_cache: MemoryCache,
        dataset: dict[str, Any],
        scoped_dataset: dict[str, Any],
        workflow_recorder: MemberOutcomeWorkflow,
        context: InfrahubContext,
    ) -> None:
        seeded = await self.seed(
            db=db,
            client=client,
            default_branch=default_branch,
            memory_cache=memory_cache,
            dataset=dataset,
            scoped_dataset=scoped_dataset,
            name="scoped-check-ids",
            results={"red": FAILURE, "green": SUCCESS, "blue": FAILURE},
            scope=None,
        )
        model = seeded.model.model_copy(
            update={"scope": UserCheckScope(validator_id=seeded.validator_id, check_ids=[seeded.result_ids["green"]])}
        )
        before = await self.snapshot(db=db, proposed_change_id=model.proposed_change)

        await validate_user_check_definition(model=model, context=context)

        after = await self.snapshot(db=db, proposed_change_id=model.proposed_change)
        runs = workflow_recorder.member_runs()
        assert [(run.name, run.run_reason, run.check_instance_id) for run in runs] == [
            ("green", MemberRunReason.REQUESTED, seeded.instance_ids["green"])
        ]
        assert after.validator_ids == before.validator_ids
        assert set(after.results) == set(before.results)
        # The two failed results that this run did not run still count against the validator.
        assert (after.state, after.conclusion) == (ValidatorState.COMPLETED.value, FAILURE)
        # The requested result is stored as unknown until its check writes its outcome.
        assert after.results[seeded.result_ids["green"]][0] == UNKNOWN
        assert after.results[seeded.result_ids["red"]] == before.results[seeded.result_ids["red"]]
        assert after.results[seeded.result_ids["blue"]] == before.results[seeded.result_ids["blue"]]

    async def test_a_retry_of_failed_results_runs_the_failed_and_unfinished_members_only(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        default_branch: Branch,
        memory_cache: MemoryCache,
        dataset: dict[str, Any],
        scoped_dataset: dict[str, Any],
        workflow_recorder: MemberOutcomeWorkflow,
        context: InfrahubContext,
    ) -> None:
        seeded = await self.seed(
            db=db,
            client=client,
            default_branch=default_branch,
            memory_cache=memory_cache,
            dataset=dataset,
            scoped_dataset=scoped_dataset,
            name="scoped-failed-only",
            results={"red": FAILURE, "green": SUCCESS, "blue": UNKNOWN},
            scope=UserCheckScope(retry_failed_only=True, validator_id=""),
        )
        before = await self.snapshot(db=db, proposed_change_id=seeded.model.proposed_change)

        await validate_user_check_definition(model=seeded.model, context=context)

        after = await self.snapshot(db=db, proposed_change_id=seeded.model.proposed_change)
        runs = workflow_recorder.member_runs()
        assert sorted((run.name, run.run_reason) for run in runs) == [
            ("blue", MemberRunReason.REQUESTED),
            ("red", MemberRunReason.REQUESTED),
        ]
        assert set(after.results) == set(before.results)
        assert after.results[seeded.result_ids["green"]] == before.results[seeded.result_ids["green"]]
        # Every unresolved result ran and passed, so nothing keeps the validator failed.
        assert (after.state, after.conclusion) == (ValidatorState.COMPLETED.value, SUCCESS)

    async def test_a_retry_of_failed_results_keeps_the_validator_failed_while_a_failed_result_is_left_out(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        default_branch: Branch,
        memory_cache: MemoryCache,
        dataset: dict[str, Any],
        scoped_dataset: dict[str, Any],
        workflow_recorder: MemberOutcomeWorkflow,
        context: InfrahubContext,
    ) -> None:
        seeded = await self.seed(
            db=db,
            client=client,
            default_branch=default_branch,
            memory_cache=memory_cache,
            dataset=dataset,
            scoped_dataset=scoped_dataset,
            name="scoped-failed-left-out",
            results={"red": FAILURE, "green": SUCCESS, "blue": FAILURE},
            scope=None,
        )
        model = seeded.model.model_copy(
            update={
                "scope": UserCheckScope(
                    retry_failed_only=True, validator_id=seeded.validator_id, check_ids=[seeded.result_ids["red"]]
                )
            }
        )

        await validate_user_check_definition(model=model, context=context)

        after = await self.snapshot(db=db, proposed_change_id=model.proposed_change)
        assert [run.name for run in workflow_recorder.member_runs()] == ["red"]
        assert (after.state, after.conclusion) == (ValidatorState.COMPLETED.value, FAILURE)

    async def test_a_run_that_cannot_start_leaves_an_unknown_result_that_a_retry_finds(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        default_branch: Branch,
        memory_cache: MemoryCache,
        dataset: dict[str, Any],
        scoped_dataset: dict[str, Any],
        workflow_recorder: MemberOutcomeWorkflow,
        context: InfrahubContext,
    ) -> None:
        seeded = await self.seed(
            db=db,
            client=client,
            default_branch=default_branch,
            memory_cache=memory_cache,
            dataset=dataset,
            scoped_dataset=scoped_dataset,
            name="scoped-cannot-start",
            results={"red": FAILURE, "green": SUCCESS, "blue": SUCCESS},
            scope=None,
        )
        green_only = seeded.model.model_copy(
            update={"scope": UserCheckScope(validator_id=seeded.validator_id, check_ids=[seeded.result_ids["green"]])}
        )
        workflow_recorder.outcomes["green"] = RuntimeError("The worker did not start the check")

        await validate_user_check_definition(model=green_only, context=context)

        after_failed_start = await self.snapshot(db=db, proposed_change_id=green_only.proposed_change)
        assert after_failed_start.results[seeded.result_ids["green"]] == (UNKNOWN, seeded.instance_ids["green"])
        assert (after_failed_start.state, after_failed_start.conclusion) == (ValidatorState.COMPLETED.value, FAILURE)

        workflow_recorder.reset()
        workflow_recorder.outcomes.clear()
        retry = seeded.model.model_copy(
            update={"scope": UserCheckScope(retry_failed_only=True, validator_id=seeded.validator_id)}
        )
        await validate_user_check_definition(model=retry, context=context)

        assert sorted(run.name for run in workflow_recorder.member_runs()) == ["green", "red"]

    async def test_a_run_of_a_validator_without_results_stores_an_unknown_result_for_each_member(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        default_branch: Branch,
        memory_cache: MemoryCache,
        dataset: dict[str, Any],
        scoped_dataset: dict[str, Any],
        context: InfrahubContext,
    ) -> None:
        seeded = await self.seed(
            db=db,
            client=client,
            default_branch=default_branch,
            memory_cache=memory_cache,
            dataset=dataset,
            scoped_dataset=scoped_dataset,
            name="scoped-no-results",
            results={},
            scope=UserCheckScope(validator_id=""),
        )

        await validate_user_check_definition(model=seeded.model, context=context)

        after = await self.snapshot(db=db, proposed_change_id=seeded.model.proposed_change)
        assert len(after.results) == len(MEMBER_NAMES)
        assert set(after.results.values()) == {(UNKNOWN, instance_id) for instance_id in seeded.instance_ids.values()}

    async def test_a_run_is_refused_while_the_validator_still_runs(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        default_branch: Branch,
        memory_cache: MemoryCache,
        dataset: dict[str, Any],
        scoped_dataset: dict[str, Any],
        workflow_recorder: MemberOutcomeWorkflow,
        context: InfrahubContext,
    ) -> None:
        seeded = await self.seed(
            db=db,
            client=client,
            default_branch=default_branch,
            memory_cache=memory_cache,
            dataset=dataset,
            scoped_dataset=scoped_dataset,
            name="scoped-still-running",
            results={"red": FAILURE},
            scope=UserCheckScope(retry_failed_only=True, validator_id=""),
            validator_state=ValidatorState.IN_PROGRESS,
            validator_conclusion=UNKNOWN,
        )
        before = await self.snapshot(db=db, proposed_change_id=seeded.model.proposed_change)

        with pytest.raises(
            ValidationError,
            match=r"^The previous user checks of scoped-still-running did not complete\. Run the user checks again\.$",
        ):
            await validate_user_check_definition(model=seeded.model, context=context)

        assert workflow_recorder.member_runs() == []
        assert await self.snapshot(db=db, proposed_change_id=seeded.model.proposed_change) == before

    @pytest.mark.parametrize(
        ("name", "scope", "results", "message"),
        [
            pytest.param(
                "scoped-refused-validator",
                UserCheckScope(validator_id="not-the-validator"),
                {"red": FAILURE},
                r"^The user validator does not belong to this proposed change and definition\.$",
                id="another_validator",
            ),
            pytest.param(
                "scoped-refused-results",
                UserCheckScope(validator_id="", check_ids=["not-a-result"]),
                {"red": FAILURE},
                r"^The selected user checks no longer belong to this validator\. Refresh the checks view\.$",
                id="a_result_of_no_validator",
            ),
            pytest.param(
                "scoped-refused-nothing-failed",
                UserCheckScope(retry_failed_only=True, validator_id=""),
                {"red": SUCCESS},
                r"^No failed user check was found for scoped-refused-nothing-failed\. Run the user checks again\.$",
                id="nothing_failed",
            ),
        ],
    )
    async def test_a_run_that_cannot_be_planned_is_refused_and_changes_nothing(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        default_branch: Branch,
        memory_cache: MemoryCache,
        dataset: dict[str, Any],
        scoped_dataset: dict[str, Any],
        workflow_recorder: MemberOutcomeWorkflow,
        context: InfrahubContext,
        name: str,
        scope: UserCheckScope,
        results: dict[str, str],
        message: str,
    ) -> None:
        seeded = await self.seed(
            db=db,
            client=client,
            default_branch=default_branch,
            memory_cache=memory_cache,
            dataset=dataset,
            scoped_dataset=scoped_dataset,
            name=name,
            results=results,
            scope=scope,
        )
        before = await self.snapshot(db=db, proposed_change_id=seeded.model.proposed_change)

        with pytest.raises(ValidationError, match=message):
            await validate_user_check_definition(model=seeded.model, context=context)

        assert workflow_recorder.member_runs() == []
        assert await self.snapshot(db=db, proposed_change_id=seeded.model.proposed_change) == before

    async def test_a_run_of_requested_results_keeps_a_failure_that_no_result_explains(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        default_branch: Branch,
        memory_cache: MemoryCache,
        dataset: dict[str, Any],
        scoped_dataset: dict[str, Any],
        workflow_recorder: MemberOutcomeWorkflow,
        context: InfrahubContext,
    ) -> None:
        """A member check that raised fails the validator without storing a failed result."""
        seeded = await self.seed(
            db=db,
            client=client,
            default_branch=default_branch,
            memory_cache=memory_cache,
            dataset=dataset,
            scoped_dataset=scoped_dataset,
            name="scoped-untracked-failure",
            results={"red": SUCCESS, "green": SUCCESS},
            scope=None,
        )
        green_only = seeded.model.model_copy(
            update={"scope": UserCheckScope(validator_id=seeded.validator_id, check_ids=[seeded.result_ids["green"]])}
        )

        await validate_user_check_definition(model=green_only, context=context)

        after_some_members = await self.snapshot(db=db, proposed_change_id=green_only.proposed_change)
        assert [run.name for run in workflow_recorder.member_runs()] == ["green"]
        assert (after_some_members.state, after_some_members.conclusion) == (ValidatorState.COMPLETED.value, FAILURE)

        # A run of the validator covers every member that a full run would run, so it can end that failure.
        workflow_recorder.reset()
        whole = seeded.model.model_copy(update={"scope": UserCheckScope(validator_id=seeded.validator_id)})
        await validate_user_check_definition(model=whole, context=context)

        after_validator = await self.snapshot(db=db, proposed_change_id=whole.proposed_change)
        assert sorted(run.name for run in workflow_recorder.member_runs()) == ["blue", "green", "red"]
        assert (after_validator.state, after_validator.conclusion) == (ValidatorState.COMPLETED.value, SUCCESS)

    async def test_a_run_marks_the_result_that_the_member_check_updates_and_keeps_the_validator_failed_for_a_second_one(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        default_branch: Branch,
        memory_cache: MemoryCache,
        dataset: dict[str, Any],
        scoped_dataset: dict[str, Any],
        workflow_recorder: MemberOutcomeWorkflow,
        context: InfrahubContext,
    ) -> None:
        seeded = await self.seed(
            db=db,
            client=client,
            default_branch=default_branch,
            memory_cache=memory_cache,
            dataset=dataset,
            scoped_dataset=scoped_dataset,
            name="scoped-two-results",
            results={"red": FAILURE},
            scope=UserCheckScope(retry_failed_only=True, validator_id=""),
        )
        second = await Node.init(db=db, schema=InfrahubKind.STANDARDCHECK)
        await second.new(
            db=db,
            name="red",
            origin=dataset["repository"].id,
            kind="CheckDefinition",
            validator=seeded.validator_id,
            conclusion=FAILURE,
            severity="critical",
            check_instance_id=seeded.instance_ids["red"],
        )
        await second.save(db=db)
        first_id, second_id = sorted([seeded.result_ids["red"], second.id])

        await validate_user_check_definition(model=seeded.model, context=context)

        after = await self.snapshot(db=db, proposed_change_id=seeded.model.proposed_change)
        assert [run.name for run in workflow_recorder.member_runs()] == ["red"]
        # The check of a member updates the result with the lowest ID, so that one is marked and the other is not.
        assert after.results[first_id][0] == UNKNOWN
        assert after.results[second_id][0] == FAILURE
        assert (after.state, after.conclusion) == (ValidatorState.COMPLETED.value, FAILURE)

    async def test_a_member_whose_node_is_gone_does_not_run_and_keeps_its_failed_result_against_the_validator(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        default_branch: Branch,
        memory_cache: MemoryCache,
        dataset: dict[str, Any],
        scoped_dataset: dict[str, Any],
        workflow_recorder: MemberOutcomeWorkflow,
        context: InfrahubContext,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        seeded = await self.seed(
            db=db,
            client=client,
            default_branch=default_branch,
            memory_cache=memory_cache,
            dataset=dataset,
            scoped_dataset=scoped_dataset,
            name="scoped-node-gone",
            results={"red": FAILURE, "blue": FAILURE},
            scope=UserCheckScope(retry_failed_only=True, validator_id=""),
        )
        blue_id = dataset["tags"]["blue"].id
        load_member_nodes = CheckMemberLoader.load_member_nodes

        async def load_without_blue(
            loader: CheckMemberLoader, *, members: Sequence[GroupMember], parameters: Any
        ) -> dict[str, InfrahubNode]:
            nodes = await load_member_nodes(loader, members=members, parameters=parameters)
            return {member_id: node for member_id, node in nodes.items() if member_id != blue_id}

        monkeypatch.setattr(CheckMemberLoader, "load_member_nodes", load_without_blue)

        await validate_user_check_definition(model=seeded.model, context=context)

        after = await self.snapshot(db=db, proposed_change_id=seeded.model.proposed_change)
        assert [run.name for run in workflow_recorder.member_runs()] == ["red"]
        assert after.results[seeded.result_ids["blue"]] == (FAILURE, seeded.instance_ids["blue"])
        assert (after.state, after.conclusion) == (ValidatorState.COMPLETED.value, FAILURE)

    async def test_a_run_is_refused_when_the_proposed_change_is_not_open(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        default_branch: Branch,
        memory_cache: MemoryCache,
        dataset: dict[str, Any],
        scoped_dataset: dict[str, Any],
        workflow_recorder: MemberOutcomeWorkflow,
        context: InfrahubContext,
    ) -> None:
        seeded = await self.seed(
            db=db,
            client=client,
            default_branch=default_branch,
            memory_cache=memory_cache,
            dataset=dataset,
            scoped_dataset=scoped_dataset,
            name="scoped-closed-proposed-change",
            results={"red": FAILURE},
            scope=UserCheckScope(retry_failed_only=True, validator_id=""),
            proposed_change_state=ProposedChangeState.CLOSED.value,
        )
        before = await self.snapshot(db=db, proposed_change_id=seeded.model.proposed_change)

        with pytest.raises(
            ValidationError, match=r"^Unable to trigger check on proposed changes that aren't in the open state$"
        ):
            await validate_user_check_definition(model=seeded.model, context=context)

        assert workflow_recorder.member_runs() == []
        assert await self.snapshot(db=db, proposed_change_id=seeded.model.proposed_change) == before

    async def seed_two_definitions(
        self,
        *,
        db: InfrahubDatabase,
        client: InfrahubClient,
        default_branch: Branch,
        memory_cache: MemoryCache,
        dataset: dict[str, Any],
        scoped_dataset: dict[str, Any],
        name: str,
        results_by_definition: dict[str, dict[str, str]],
        states_by_definition: dict[str, ValidatorState] | None = None,
    ) -> tuple[RequestProposedChangeUserChecks, dict[str, SeededValidator]]:
        definitions = {
            suffix: await self.create_definition_model(
                db=db, dataset=dataset, scoped_dataset=scoped_dataset, name=f"{name}-{suffix}"
            )
            for suffix in results_by_definition
        }
        await create_branch(db=db, branch_name=name)
        proposed_change = await Node.init(db=db, schema=InfrahubKind.PROPOSEDCHANGE)
        await proposed_change.new(db=db, name=name, source_branch=name, destination_branch=default_branch.name)
        await proposed_change.save(db=db)
        pipeline_id = uuid.uuid4()
        await set_diff_summary_cache(pipeline_id=pipeline_id, diff_summary=[], cache=memory_cache)
        seeded: dict[str, SeededValidator] = {}
        for suffix, results in results_by_definition.items():
            validator_id, result_ids, instance_ids, _ = await self.seed_validator(
                db=db,
                client=client,
                dataset=dataset,
                definition=definitions[suffix],
                proposed_change_id=proposed_change.id,
                branch_name=name,
                results=results,
                validator_state=(states_by_definition or {}).get(suffix, ValidatorState.COMPLETED),
            )
            seeded[suffix] = SeededValidator(
                model=RequestUserCheckDefinitionCheck(
                    proposed_change=proposed_change.id,
                    source_branch=name,
                    source_branch_sync_with_git=False,
                    destination_branch=default_branch.name,
                    branch_diff=ProposedChangeBranchDiff(pipeline_id=pipeline_id),
                    check_definition=definitions[suffix],
                    selection_reasons=[],
                ),
                validator_id=validator_id,
                result_ids=result_ids,
                instance_ids=instance_ids,
                stale_result_id=None,
            )
        request = RequestProposedChangeUserChecks(
            proposed_change=proposed_change.id,
            source_branch=name,
            source_branch_sync_with_git=False,
            destination_branch=default_branch.name,
            branch_diff=ProposedChangeBranchDiff(pipeline_id=pipeline_id),
        )
        return request, seeded

    @staticmethod
    def submitted(workflow_recorder: WorkflowRecorder) -> list[Any]:
        return [
            call["parameters"]["model"]
            for call in workflow_recorder.get_submit_calls_for(REQUEST_USER_CHECK_DEFINITION_CHECK)
        ]

    async def test_a_run_of_a_validator_submits_its_definition_only_and_deletes_no_other_validator(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        default_branch: Branch,
        memory_cache: MemoryCache,
        dataset: dict[str, Any],
        scoped_dataset: dict[str, Any],
        workflow_recorder: MemberOutcomeWorkflow,
        context: InfrahubContext,
    ) -> None:
        request, seeded = await self.seed_two_definitions(
            db=db,
            client=client,
            default_branch=default_branch,
            memory_cache=memory_cache,
            dataset=dataset,
            scoped_dataset=scoped_dataset,
            name="pipeline-validator",
            results_by_definition={"first": {"red": FAILURE}, "second": {"red": SUCCESS}},
        )
        scope = UserCheckScope(validator_id=seeded["first"].validator_id)

        await request_proposed_change_user_checks(model=request.model_copy(update={"scope": scope}), context=context)

        submitted = self.submitted(workflow_recorder)
        assert len(submitted) == 1
        assert not isinstance(submitted[0], RequestUserCheckValidatorDeletion)
        assert submitted[0].check_definition.definition_name == "pipeline-validator-first"
        assert submitted[0].scope == scope
        assert submitted[0].selection_reasons == []

    async def test_a_retry_of_failed_results_submits_the_definitions_of_the_validators_with_a_failed_result(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        default_branch: Branch,
        memory_cache: MemoryCache,
        dataset: dict[str, Any],
        scoped_dataset: dict[str, Any],
        workflow_recorder: MemberOutcomeWorkflow,
        context: InfrahubContext,
    ) -> None:
        request, seeded = await self.seed_two_definitions(
            db=db,
            client=client,
            default_branch=default_branch,
            memory_cache=memory_cache,
            dataset=dataset,
            scoped_dataset=scoped_dataset,
            name="pipeline-failed-only",
            results_by_definition={"first": {"red": SUCCESS}, "second": {"red": FAILURE, "green": UNKNOWN}},
        )

        await request_proposed_change_user_checks(
            model=request.model_copy(update={"scope": UserCheckScope(retry_failed_only=True)}), context=context
        )

        submitted = self.submitted(workflow_recorder)
        assert [(model.check_definition.definition_name, model.scope) for model in submitted] == [
            (
                "pipeline-failed-only-second",
                UserCheckScope(retry_failed_only=True, validator_id=seeded["second"].validator_id),
            )
        ]

    async def test_a_retry_of_failed_results_leaves_out_a_validator_that_still_runs(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        default_branch: Branch,
        memory_cache: MemoryCache,
        dataset: dict[str, Any],
        scoped_dataset: dict[str, Any],
        workflow_recorder: MemberOutcomeWorkflow,
        context: InfrahubContext,
    ) -> None:
        request, seeded = await self.seed_two_definitions(
            db=db,
            client=client,
            default_branch=default_branch,
            memory_cache=memory_cache,
            dataset=dataset,
            scoped_dataset=scoped_dataset,
            name="pipeline-one-running",
            results_by_definition={"first": {"red": FAILURE}, "second": {"red": FAILURE}},
            states_by_definition={"first": ValidatorState.IN_PROGRESS},
        )

        await request_proposed_change_user_checks(
            model=request.model_copy(update={"scope": UserCheckScope(retry_failed_only=True)}), context=context
        )

        assert [
            (model.check_definition.definition_name, model.scope) for model in self.submitted(workflow_recorder)
        ] == [
            (
                "pipeline-one-running-second",
                UserCheckScope(retry_failed_only=True, validator_id=seeded["second"].validator_id),
            )
        ]

    @pytest.mark.parametrize(
        ("scope", "message"),
        [
            pytest.param(
                UserCheckScope(validator_id="not-a-validator"),
                r"^The user validator does not belong to this proposed change\.$",
                id="another_validator",
            ),
            pytest.param(
                UserCheckScope(retry_failed_only=True),
                r"^No failed user check was found in this proposed change\. Run the user checks again\.$",
                id="nothing_failed",
            ),
        ],
    )
    async def test_a_run_without_a_validator_to_run_is_refused_and_submits_nothing(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        default_branch: Branch,
        memory_cache: MemoryCache,
        dataset: dict[str, Any],
        scoped_dataset: dict[str, Any],
        workflow_recorder: MemberOutcomeWorkflow,
        context: InfrahubContext,
        scope: UserCheckScope,
        message: str,
    ) -> None:
        request, _ = await self.seed_two_definitions(
            db=db,
            client=client,
            default_branch=default_branch,
            memory_cache=memory_cache,
            dataset=dataset,
            scoped_dataset=scoped_dataset,
            name=f"pipeline-refused-{scope.retry_failed_only}",
            results_by_definition={"first": {"red": SUCCESS}},
        )

        with pytest.raises(ValidationError, match=message):
            await request_proposed_change_user_checks(
                model=request.model_copy(update={"scope": scope}), context=context
            )

        assert workflow_recorder.submit_calls == []
