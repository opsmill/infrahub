from __future__ import annotations

import logging
import shutil
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import uuid4

import pytest
from infrahub_sdk.protocols import (
    CoreCheckDefinition,
    CoreCheckInstance,
    CoreGraphQLQuery,
    CoreGraphQLQueryGroup,
    CoreStandardCheck,
)
from prefect.client.orchestration import get_client as get_prefect_client
from prefect.client.schemas.filters import FlowFilter, FlowFilterName, FlowRunFilter, FlowRunFilterTags

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.checks.models import CheckDefinitionRunSource, CheckDefinitionRunSummary, RequestCheckDefinitionRun
from infrahub.checks.tasks import request_check_definition_run, run_check_definitions
from infrahub.context import BranchContext, InfrahubContext
from infrahub.core.constants import InfrahubKind, ValidatorConclusion
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.regeneration.models import MemberRunReason
from infrahub.exceptions import RepositoryFileNotFoundError
from infrahub.git.models import UserCheckData, UserCheckValidation
from infrahub.git.tasks import run_user_check
from infrahub.utils import get_fixtures_dir
from infrahub.workflows.constants import WorkflowTag
from tests.constants import TestKind
from tests.helpers.file_repo import FileRepo
from tests.helpers.schema import CAR_SCHEMA, load_schema
from tests.helpers.test_app import TestInfrahubApp

if TYPE_CHECKING:
    from collections.abc import Generator

    from infrahub_sdk import InfrahubClient

    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase
    from tests.adapters.message_bus import BusSimulator

TARGETED_DEFINITION = "owner_age_check"
GLOBAL_DEFINITION = "car_description_check"


COMPLETED_ENTRY = "-----------------------\nMessage: Check succesfully completed\nLevel: INFO\n"


def passed_message(owner: str, number_of_cars: int) -> str:
    return (
        "-----------------------\n"
        f"Message: Check passed for {owner}, owner of {number_of_cars} car(s)\n"
        "Level: INFO\n"
        f"{COMPLETED_ENTRY}"
    )


def run_flow_messages(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [record.getMessage() for record in caplog.records if record.name == "prefect.flow_runs"]


class TestCheckDefinitionRun(TestInfrahubApp):
    @pytest.fixture(scope="class")
    def car_dealership_copy(self) -> Generator[tuple[Path, str]]:
        """Copies the car-dealership repository under a name that no other test module imports."""
        source_folder = Path(get_fixtures_dir(), "repos", "car-dealership")
        new_folder_name = "car-dealership-check-run"
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_path = Path(temp_dir)
            shutil.copytree(source_folder, temp_path / new_folder_name)
            yield temp_path, new_folder_name

    @pytest.fixture(scope="class")
    async def infrahub_context(
        self, db: InfrahubDatabase, initialize_registry: None, default_branch: Branch
    ) -> InfrahubContext:
        admin_account = await NodeManager.get_one_by_hfid(
            db=db, kind=InfrahubKind.ACCOUNT, hfid=["admin"], raise_on_error=True
        )
        return InfrahubContext(
            account=AccountSession(authenticated=True, account_id=admin_account.id, auth_type=AuthType.API),
            branch=BranchContext(name=default_branch.name, id=str(default_branch.uuid)),
        )

    @pytest.fixture(scope="class")
    async def initial_dataset(
        self,
        db: InfrahubDatabase,
        initialize_registry: None,
        git_repos_source_dir_module_scope: Path,
        client: InfrahubClient,
        bus_simulator: BusSimulator,
        car_dealership_copy: tuple[Path, str],
    ) -> dict[str, str]:
        await load_schema(db, schema=CAR_SCHEMA)
        john = await Node.init(schema=TestKind.PERSON, db=db)
        await john.new(db=db, name="John", height=175, age=25)
        await john.save(db=db)
        koenigsegg = await Node.init(schema=TestKind.MANUFACTURER, db=db)
        await koenigsegg.new(db=db, name="Koenigsegg")
        await koenigsegg.save(db=db)
        people = await Node.init(schema=InfrahubKind.STANDARDGROUP, db=db)
        await people.new(db=db, name="people", members=[john])
        await people.save(db=db)
        jesko = await Node.init(schema=TestKind.CAR, db=db)
        await jesko.new(
            db=db, name="Jesko", color="Red", description="A mid-engine sports car", owner=john, manufacturer=koenigsegg
        )
        await jesko.save(db=db)

        repo_path, repo_name = car_dealership_copy
        FileRepo(name=repo_name, local_repo_base_path=repo_path, sources_directory=git_repos_source_dir_module_scope)
        repository = await client.create(
            kind=InfrahubKind.REPOSITORY,
            data={"name": "dealership-check-run", "location": f"{git_repos_source_dir_module_scope}/{repo_name}"},
        )
        await repository.save()
        return {"repository": repository.id, "john": john.id, "people": people.id}

    @pytest.fixture(scope="class")
    async def branch_data(self, initial_dataset: dict[str, str], client: InfrahubClient) -> dict[str, str]:
        """A branch on which Paul joined the target group."""
        branch_name = f"check-run-{uuid4()}"
        await client.branch.create(branch_name=branch_name, sync_with_git=True)
        paul = await client.create(
            kind=TestKind.PERSON, branch=branch_name, data={"name": "Paul", "height": 182, "age": 40}
        )
        await paul.save()
        people = await client.get(kind=InfrahubKind.STANDARDGROUP, id=initial_dataset["people"], branch=branch_name)
        await people.members.fetch()
        people.members.add(paul.id)
        await people.save()
        targeted = await client.get(kind=CoreCheckDefinition, name__value=TARGETED_DEFINITION, branch=branch_name)
        global_check = await client.get(kind=CoreCheckDefinition, name__value=GLOBAL_DEFINITION, branch=branch_name)
        return {
            **initial_dataset,
            "branch": branch_name,
            "paul": paul.id,
            "targeted": targeted.id,
            "global": global_check.id,
        }

    @staticmethod
    async def read_instances(
        client: InfrahubClient, definition_id: str, branch: str
    ) -> dict[str | None, CoreCheckInstance]:
        instances = await client.filters(
            kind=CoreCheckInstance, definition__ids=[definition_id], branch=branch, populate_store=False
        )
        return {instance.object.id: instance for instance in instances}

    @staticmethod
    def instance_states(
        instances: dict[str | None, CoreCheckInstance],
    ) -> dict[str | None, tuple[str, str, str, str, str | None, str | None]]:
        return {
            member_id: (
                instance.id,
                instance.name.value,
                instance.conclusion.value,
                instance.severity.value,
                instance.message.value,
                instance.last_run_at.value,
            )
            for member_id, instance in instances.items()
        }

    async def test_run_over_every_member(
        self,
        client: InfrahubClient,
        infrahub_context: InfrahubContext,
        branch_data: dict[str, str],
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        branch = branch_data["branch"]
        # The import of the repository on the default branch already ran the check for John there.
        main_before = await self.read_instances(client=client, definition_id=branch_data["targeted"], branch="main")
        john_on_main = main_before[branch_data["john"]]
        assert list(main_before) == [branch_data["john"]]
        assert (john_on_main.name.value, john_on_main.conclusion.value, john_on_main.message.value) == (
            f"{TARGETED_DEFINITION}: John",
            ValidatorConclusion.SUCCESS.value,
            passed_message(owner="John", number_of_cars=1),
        )
        model = RequestCheckDefinitionRun(
            branch=branch,
            check_definition_id=branch_data["targeted"],
            repository_id=branch_data["repository"],
            source=CheckDefinitionRunSource.USER,
        )

        with caplog.at_level(logging.INFO, logger="prefect.flow_runs"):
            summary = await request_check_definition_run(model=model, context=infrahub_context)

        assert summary == CheckDefinitionRunSummary(counts_by_reason={MemberRunReason.EVERY_MEMBER: 2})
        instances = await self.read_instances(client=client, definition_id=branch_data["targeted"], branch=branch)
        assert sorted(instances, key=str) == sorted([branch_data["john"], branch_data["paul"]])
        john = instances[branch_data["john"]]
        paul = instances[branch_data["paul"]]
        assert (john.name.value, john.conclusion.value, john.severity.value, john.message.value) == (
            f"{TARGETED_DEFINITION}: John",
            ValidatorConclusion.SUCCESS.value,
            "info",
            passed_message(owner="John", number_of_cars=1),
        )
        assert (paul.name.value, paul.conclusion.value, paul.severity.value, paul.message.value) == (
            f"{TARGETED_DEFINITION}: Paul",
            ValidatorConclusion.SUCCESS.value,
            "info",
            passed_message(owner="Paul", number_of_cars=0),
        )
        assert john.last_run_at.value is not None
        assert paul.last_run_at.value is not None

        main_after = await self.read_instances(client=client, definition_id=branch_data["targeted"], branch="main")
        assert self.instance_states(main_after) == self.instance_states(main_before)
        assert john.id == john_on_main.id
        assert john.last_run_at.value != john_on_main.last_run_at.value
        assert await client.filters(kind=CoreStandardCheck) == []

        messages = run_flow_messages(caplog)
        assert f"{TARGETED_DEFINITION} on {branch}: 2 ran: 2 every member" in messages
        assert "The check of 'John' runs because of: every_member" in messages
        assert "The check of 'Paul' runs because of: every_member" in messages

    async def test_member_run_is_tagged_with_its_check_instance(
        self, client: InfrahubClient, branch_data: dict[str, str]
    ) -> None:
        instances = await self.read_instances(
            client=client, definition_id=branch_data["targeted"], branch=branch_data["branch"]
        )
        branch = branch_data["branch"]
        instance_tag = WorkflowTag.RELATED_NODE.render(identifier=instances[branch_data["john"]].id)

        async with get_prefect_client(sync_client=False) as prefect:
            runs = await prefect.read_flow_runs(
                flow_filter=FlowFilter(name=FlowFilterName(any_=["git-repository-run-user-check"])),
                flow_run_filter=FlowRunFilter(tags=FlowRunFilterTags(all_=[instance_tag])),
            )

        # John's check instance comes from the default branch, where the import of the repository ran it first.
        runs_by_branch = {run.parameters["model"]["branch_name"]: run for run in runs}
        assert len(runs) == 2
        assert sorted(runs_by_branch) == sorted(["main", branch])
        related_node_prefix = WorkflowTag.RELATED_NODE.render(identifier="")
        branch_run_tags = runs_by_branch[branch].tags
        assert {tag for tag in branch_run_tags if tag.startswith(related_node_prefix)} == {instance_tag}

    async def test_check_query_subscribes_the_check_instances(
        self, client: InfrahubClient, branch_data: dict[str, str]
    ) -> None:
        branch = branch_data["branch"]
        instances = await self.read_instances(client=client, definition_id=branch_data["targeted"], branch=branch)
        query = await client.get(kind=CoreGraphQLQuery, name__value="car_owner_age", branch=branch)

        groups = await client.filters(
            kind=CoreGraphQLQueryGroup, query__ids=[query.id], branch=branch, include=["subscribers"]
        )
        main_groups = await client.filters(
            kind=CoreGraphQLQueryGroup, query__ids=[query.id], branch="main", include=["subscribers"]
        )

        main_instances = await self.read_instances(client=client, definition_id=branch_data["targeted"], branch="main")

        subscriber_ids = {peer.id for group in groups for peer in group.subscribers.peers}
        assert subscriber_ids == {instances[branch_data["john"]].id, instances[branch_data["paul"]].id}
        # Only the run of the import on the default branch subscribed an instance there: John's.
        assert list(main_instances) == [branch_data["john"]]
        main_subscriber_ids = {peer.id for group in main_groups for peer in group.subscribers.peers}
        assert main_subscriber_ids == {main_instances[branch_data["john"]].id}

    async def test_run_of_named_members_deletes_no_check_instance(
        self,
        client: InfrahubClient,
        infrahub_context: InfrahubContext,
        branch_data: dict[str, str],
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        branch = branch_data["branch"]
        before = await self.read_instances(client=client, definition_id=branch_data["targeted"], branch=branch)
        people = await client.get(kind=InfrahubKind.STANDARDGROUP, id=branch_data["people"], branch=branch)
        await people.members.fetch()
        people.members.remove(branch_data["paul"])
        await people.save()
        model = RequestCheckDefinitionRun(
            branch=branch,
            check_definition_id=branch_data["targeted"],
            repository_id=branch_data["repository"],
            target_members=[branch_data["john"], "not-a-member"],
            source=CheckDefinitionRunSource.USER,
        )

        with caplog.at_level(logging.INFO, logger="prefect.flow_runs"):
            summary = await request_check_definition_run(model=model, context=infrahub_context)

        assert summary == CheckDefinitionRunSummary(counts_by_reason={MemberRunReason.REQUESTED: 1})
        after = await self.read_instances(client=client, definition_id=branch_data["targeted"], branch=branch)
        assert {member_id: instance.id for member_id, instance in after.items()} == {
            member_id: instance.id for member_id, instance in before.items()
        }
        john_before = before[branch_data["john"]].last_run_at.value
        john_after = after[branch_data["john"]].last_run_at.value
        assert john_before is not None
        assert john_after is not None
        assert john_after > john_before
        assert after[branch_data["paul"]].last_run_at.value == before[branch_data["paul"]].last_run_at.value

        messages = run_flow_messages(caplog)
        assert "Ignored nodes that are not members of the target group: not-a-member" in messages
        assert f"{TARGETED_DEFINITION} on {branch}: 1 ran: 1 requested" in messages
        assert "The check of 'John' runs because of: requested" in messages
        assert "The check of 'Paul' runs because of: requested" not in messages

    async def test_global_check_run(
        self, client: InfrahubClient, infrahub_context: InfrahubContext, branch_data: dict[str, str]
    ) -> None:
        branch = branch_data["branch"]
        model = RequestCheckDefinitionRun(
            branch=branch,
            check_definition_id=branch_data["global"],
            repository_id=branch_data["repository"],
            source=CheckDefinitionRunSource.USER,
        )

        summary = await request_check_definition_run(model=model, context=infrahub_context)

        assert summary == CheckDefinitionRunSummary(counts_by_reason={MemberRunReason.EVERY_MEMBER: 1})
        instances = await self.read_instances(client=client, definition_id=branch_data["global"], branch=branch)
        assert list(instances) == [None]
        instance = instances[None]
        assert (instance.name.value, instance.conclusion.value, instance.severity.value, instance.message.value) == (
            GLOBAL_DEFINITION,
            ValidatorConclusion.SUCCESS.value,
            "info",
            COMPLETED_ENTRY,
        )

    async def test_run_with_a_validator_updates_the_result(
        self, db: InfrahubDatabase, client: InfrahubClient, branch_data: dict[str, str]
    ) -> None:
        branch = branch_data["branch"]
        instances = await self.read_instances(client=client, definition_id=branch_data["targeted"], branch=branch)
        john_instance = instances[branch_data["john"]]
        proposed_change = await Node.init(schema=InfrahubKind.PROPOSEDCHANGE, db=db)
        await proposed_change.new(db=db, name=f"check-run-{uuid4()}", source_branch=branch, destination_branch="main")
        await proposed_change.save(db=db)
        validator = await client.create(
            kind=InfrahubKind.USERVALIDATOR,
            data={
                "label": "Check: owner_age_check",
                "proposed_change": proposed_change.id,
                "check_definition": branch_data["targeted"],
                "repository": branch_data["repository"],
            },
        )
        await validator.save()
        previous = await client.create(
            kind=CoreStandardCheck,
            data={
                "name": "John",
                "origin": branch_data["repository"],
                "kind": "CheckDefinition",
                "validator": validator.id,
                "created_at": "2026-01-01T00:00:00Z",
                "message": "previous run",
                "conclusion": ValidatorConclusion.FAILURE.value,
                "severity": "critical",
                "check_instance_id": john_instance.id,
            },
        )
        await previous.save()
        repository = await client.get(kind=InfrahubKind.REPOSITORY, id=branch_data["repository"], branch=branch)

        conclusion = await run_user_check(
            model=UserCheckData(
                validation=UserCheckValidation(proposed_change_id=proposed_change.id, validator_id=validator.id),
                check_definition_id=branch_data["targeted"],
                commit=repository.commit.value,
                repository_id=branch_data["repository"],
                repository_name=repository.name.value,
                repository_kind=InfrahubKind.REPOSITORY,
                branch_name=branch,
                file_path="checks/car_owner_age.py",
                class_name="Check",
                variables={"owner": "John"},
                name="John",
                timeout=10,
                check_instance_id=john_instance.id,
                run_reason=MemberRunReason.IMPACTED,
            )
        )

        assert conclusion == ValidatorConclusion.SUCCESS
        results = await client.filters(kind=CoreStandardCheck, validator__ids=[validator.id])
        assert [result.id for result in results] == [previous.id]
        result = results[0]
        assert (
            result.message.value,
            result.conclusion.value,
            result.severity.value,
            result.check_instance_id.value,
        ) == (
            passed_message(owner="John", number_of_cars=1),
            ValidatorConclusion.SUCCESS.value,
            "info",
            john_instance.id,
        )
        assert result.created_at.value != "2026-01-01T00:00:00Z"

        instance_tag = WorkflowTag.RELATED_NODE.render(identifier=john_instance.id)
        async with get_prefect_client(sync_client=False) as prefect:
            runs = await prefect.read_flow_runs(
                flow_filter=FlowFilter(name=FlowFilterName(any_=["git-repository-run-user-check"])),
                flow_run_filter=FlowRunFilter(
                    tags=FlowRunFilterTags(
                        all_=[instance_tag, WorkflowTag.RELATED_NODE.render(identifier=proposed_change.id)]
                    )
                ),
            )
        assert len(runs) == 1

    async def test_check_that_cannot_run_stores_its_failure_and_raises(
        self, db: InfrahubDatabase, client: InfrahubClient, branch_data: dict[str, str]
    ) -> None:
        branch = branch_data["branch"]
        instances = await self.read_instances(client=client, definition_id=branch_data["targeted"], branch=branch)
        john_instance = instances[branch_data["john"]]
        assert john_instance.conclusion.value == ValidatorConclusion.SUCCESS.value
        proposed_change = await Node.init(schema=InfrahubKind.PROPOSEDCHANGE, db=db)
        await proposed_change.new(db=db, name=f"check-run-{uuid4()}", source_branch=branch, destination_branch="main")
        await proposed_change.save(db=db)
        validator = await client.create(
            kind=InfrahubKind.USERVALIDATOR,
            data={
                "label": "Check: owner_age_check",
                "proposed_change": proposed_change.id,
                "check_definition": branch_data["targeted"],
                "repository": branch_data["repository"],
            },
        )
        await validator.save()
        repository = await client.get(kind=InfrahubKind.REPOSITORY, id=branch_data["repository"], branch=branch)
        commit = repository.commit.value
        expected_message = (
            f"FATAL Error/n:Unable to find the file at '{repository.name.value}::{commit}::checks/missing.py'."
        )

        with pytest.raises(
            RepositoryFileNotFoundError, match=r"^Unable to find the file at '.+::checks/missing\.py'\.$"
        ):
            await run_user_check(
                model=UserCheckData(
                    validation=UserCheckValidation(proposed_change_id=proposed_change.id, validator_id=validator.id),
                    check_definition_id=branch_data["targeted"],
                    commit=commit,
                    repository_id=branch_data["repository"],
                    repository_name=repository.name.value,
                    repository_kind=InfrahubKind.REPOSITORY,
                    branch_name=branch,
                    file_path="checks/missing.py",
                    class_name="Check",
                    variables={"owner": "John"},
                    name="John",
                    timeout=10,
                    check_instance_id=john_instance.id,
                    run_reason=MemberRunReason.IMPACTED,
                )
            )

        after = await self.read_instances(client=client, definition_id=branch_data["targeted"], branch=branch)
        john_after = after[branch_data["john"]]
        assert (john_after.conclusion.value, john_after.severity.value, john_after.message.value) == (
            ValidatorConclusion.FAILURE.value,
            "critical",
            expected_message,
        )
        results = await client.filters(kind=CoreStandardCheck, validator__ids=[validator.id])
        assert [
            (
                result.name.value,
                result.conclusion.value,
                result.severity.value,
                result.message.value,
                result.check_instance_id.value,
            )
            for result in results
        ] == [("John", ValidatorConclusion.FAILURE.value, "critical", expected_message, john_instance.id)]

    async def test_run_after_the_check_instance_was_deleted(
        self,
        client: InfrahubClient,
        branch_data: dict[str, str],
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        branch = branch_data["branch"]
        instances = await self.read_instances(client=client, definition_id=branch_data["targeted"], branch=branch)
        paul_instance = instances[branch_data["paul"]]
        repository = await client.get(kind=InfrahubKind.REPOSITORY, id=branch_data["repository"], branch=branch)
        model = UserCheckData(
            check_definition_id=branch_data["targeted"],
            commit=repository.commit.value,
            repository_id=branch_data["repository"],
            repository_name=repository.name.value,
            repository_kind=InfrahubKind.REPOSITORY,
            branch_name=branch,
            file_path="checks/car_owner_age.py",
            class_name="Check",
            variables={"owner": "Paul"},
            name="Paul",
            timeout=10,
            check_instance_id=paul_instance.id,
            run_reason=MemberRunReason.EVERY_MEMBER,
        )
        await paul_instance.delete()

        with caplog.at_level(logging.INFO, logger="prefect.flow_runs"):
            conclusion = await run_user_check(model=model)

        # The query cannot subscribe an instance that is already gone, so the check itself fails.
        assert conclusion == ValidatorConclusion.FAILURE
        assert (
            f"The check instance {paul_instance.id} no longer exists on branch {branch!r}, "
            "so the outcome of this run is not stored on it"
        ) in run_flow_messages(caplog)

    async def test_run_of_every_check_definition(
        self,
        client: InfrahubClient,
        infrahub_context: InfrahubContext,
        branch_data: dict[str, str],
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        branch = branch_data["branch"]
        without_query = await client.create(
            kind=CoreCheckDefinition,
            branch=branch,
            data={
                "name": "check_without_query",
                "file_path": "checks/car_overview.py",
                "class_name": "CarDescription",
                "repository": branch_data["repository"],
            },
        )
        await without_query.save()
        before = await self.read_instances(client=client, definition_id=branch_data["global"], branch=branch)

        await run_check_definitions(
            branch=branch,
            source=CheckDefinitionRunSource.USER,
            context=infrahub_context,
            exclude_repository_ids=[branch_data["repository"]],
        )
        excluded = await self.read_instances(client=client, definition_id=branch_data["global"], branch=branch)
        with caplog.at_level(logging.INFO, logger="prefect.flow_runs"):
            await run_check_definitions(
                branch=branch,
                source=CheckDefinitionRunSource.USER,
                context=infrahub_context,
                include_repository_ids=[branch_data["repository"]],
            )
        included = await self.read_instances(client=client, definition_id=branch_data["global"], branch=branch)

        assert excluded[None].last_run_at.value == before[None].last_run_at.value
        before_run_at = before[None].last_run_at.value
        included_run_at = included[None].last_run_at.value
        assert before_run_at is not None
        assert included_run_at is not None
        assert included_run_at > before_run_at
        assert await self.read_instances(client=client, definition_id=without_query.id, branch=branch) == {}
        messages = run_flow_messages(caplog)
        assert "Skipped the check definition check_without_query because it has no query" in messages
        assert f"{GLOBAL_DEFINITION} on {branch}: 1 ran: 1 every member" in messages
        assert f"{TARGETED_DEFINITION} on {branch}: 1 ran: 1 every member" in messages
