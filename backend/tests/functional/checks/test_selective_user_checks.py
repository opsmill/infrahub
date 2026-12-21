from __future__ import annotations

import logging
import shutil
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
import yaml
from infrahub_sdk.exceptions import GraphQLError
from infrahub_sdk.protocols import (
    CoreArtifactCheck,
    CoreArtifactValidator,
    CoreCheckDefinition,
    CoreCheckInstance,
    CoreGraphQLQuery,
    CoreGraphQLQueryGroup,
    CoreStandardCheck,
    CoreUserValidator,
)

from infrahub.artifacts.checks import artifact_check_name
from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.context import BranchContext, InfrahubContext
from infrahub.core.constants import InfrahubKind, RepositoryInternalStatus, ValidatorConclusion
from infrahub.core.diff.coordinator import DiffCoordinator
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.regeneration.definitions import GATHER_ARTIFACT_DEFINITIONS, parse_artifact_definitions
from infrahub.core.regeneration.member_selection import (
    ADDED_TO_TARGET_GROUP_DETAIL,
    EVERY_MEMBER_DETAIL,
    IMPACTED_DETAIL,
    NO_CHECK_INSTANCE_DETAIL,
    NO_SUBSCRIPTION_DETAIL,
    NOT_IMPACTED_DETAIL,
)
from infrahub.core.regeneration.models import MemberRunReason
from infrahub.core.registry import registry
from infrahub.dependencies.registry import get_component_registry
from infrahub.message_bus.types import ProposedChangeBranchDiff, ProposedChangeRepository
from infrahub.proposed_change.branch_diff import set_diff_summary_cache
from infrahub.proposed_change.models import RequestArtifactDefinitionCheck, RequestProposedChangeUserChecks
from infrahub.proposed_change.tasks import request_proposed_change_user_checks, validate_artifacts_generation
from infrahub.proposed_change.user_checks import NO_FINGERPRINT_DETAIL, NO_QUERY_DETAIL, NOT_SELECTED_DETAIL
from infrahub.utils import get_fixtures_dir
from infrahub.workers.dependencies import get_cache
from tests.constants import TestKind
from tests.helpers.file_repo import FileRepo
from tests.helpers.schema import CAR_SCHEMA, load_schema
from tests.helpers.test_app import TestInfrahubApp

if TYPE_CHECKING:
    from collections.abc import Generator

    from infrahub_sdk import InfrahubClient

    from infrahub.core.branch import Branch
    from infrahub.core.schema import SchemaRoot
    from infrahub.database import InfrahubDatabase
    from tests.adapters.message_bus import BusSimulator

TARGETED_DEFINITION = "owner_age_check"
GLOBAL_DEFINITION = "car_description_check"
TARGETED_QUERY = "car_owner_age"
CHECK_FILE = "checks/car_owner_age.py"
WATCHED_FILE = "objects/persons.yml"
UNRELATED_FILE = "README.md"
ARTIFACT_DEFINITION = "Ownership report"
FLOW_RUN_LOGGER = "prefect.flow_runs"
MEMBERS = ("Bob", "Jane", "John")

MERGE_PROPOSED_CHANGE = """
mutation MergeProposedChange($proposed_change: String!) {
    CoreProposedChangeMerge(data: {id: $proposed_change}) {
        ok
    }
}
"""

RUN_USER_CHECKS = """
mutation RunUserChecks($proposed_change: String!) {
    CoreProposedChangeRunCheck(data: {id: $proposed_change, check_type: USER}) {
        ok
    }
}
"""

REMOVE_SUBSCRIBER = """
mutation RemoveSubscriber($group: String!, $subscriber: String!) {
    RelationshipRemove(data: {id: $group, name: "subscribers", nodes: [{id: $subscriber}]}) {
        ok
    }
}
"""


@dataclass(frozen=True)
class Dataset:
    repository_id: str
    repository_name: str
    people_id: str
    person_ids: dict[str, str]
    targeted_id: str
    global_id: str


@dataclass(frozen=True)
class EveryMemberCase:
    name: str
    files_changed: list[str]
    change_query: bool = False
    change_definition: bool = False


EVERY_MEMBER_CASES = [
    EveryMemberCase(name="python_file", files_changed=[CHECK_FILE]),
    EveryMemberCase(name="watch_file", files_changed=[WATCHED_FILE]),
    EveryMemberCase(name="query", files_changed=[], change_query=True),
    EveryMemberCase(name="definition", files_changed=[], change_definition=True),
]


def flow_messages(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [record.getMessage() for record in caplog.records if record.name == FLOW_RUN_LOGGER]


def run_reasons(messages: list[str]) -> dict[str, str]:
    """Map each member check that ran to the reason its run logged."""
    prefix = "The check of '"
    reasons: dict[str, str] = {}
    for message in messages:
        if message.startswith(prefix) and "' runs because of: " in message:
            name, reason = message.removeprefix(prefix).split("' runs because of: ")
            reasons[name] = reason
    return reasons


def car_schema_with_unique_person_names() -> SchemaRoot:
    """The car schema, with person names unique so a query filtered by name selects one member as its root node."""
    schema = CAR_SCHEMA.model_copy(deep=True)
    for node in schema.nodes:
        if node.kind == TestKind.PERSON:
            node.get_attribute(name="name").unique = True
    return schema


def add_watch_block(config_path: Path) -> None:
    """Declare a watched file for the targeted check definition, so its dependencies list it."""
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    for definition in config["check_definitions"]:
        if definition["name"] == TARGETED_DEFINITION:
            definition["watch"] = {"files": [WATCHED_FILE]}
    config_path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")


class TestSelectiveUserChecks(TestInfrahubApp):
    @pytest.fixture(scope="class")
    def car_dealership_copy(self) -> Generator[tuple[Path, str]]:
        """Copies the car-dealership repository under a name that no other test module imports."""
        source_folder = Path(get_fixtures_dir(), "repos", "car-dealership")
        new_folder_name = "car-dealership-selective-checks"
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_path = Path(temp_dir)
            shutil.copytree(source_folder, temp_path / new_folder_name)
            add_watch_block(config_path=temp_path / new_folder_name / "initial__main" / ".infrahub.yml")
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
    async def dataset(
        self,
        db: InfrahubDatabase,
        initialize_registry: None,
        git_repos_source_dir_module_scope: Path,
        client: InfrahubClient,
        bus_simulator: BusSimulator,
        car_dealership_copy: tuple[Path, str],
    ) -> Dataset:
        """Three members in the target group, and Alice outside it, whose check fails because she owns a car at 16."""
        await load_schema(db, schema=car_schema_with_unique_person_names())
        koenigsegg = await Node.init(schema=TestKind.MANUFACTURER, db=db)
        await koenigsegg.new(db=db, name="Koenigsegg")
        await koenigsegg.save(db=db)
        persons: dict[str, Node] = {}
        for name, age in (("John", 25), ("Jane", 30), ("Bob", 40), ("Alice", 16)):
            person = await Node.init(schema=TestKind.PERSON, db=db)
            await person.new(db=db, name=name, height=170, age=age)
            await person.save(db=db)
            persons[name] = person
        people = await Node.init(schema=InfrahubKind.STANDARDGROUP, db=db)
        await people.new(db=db, name="people", members=[persons[name] for name in MEMBERS])
        await people.save(db=db)
        for car_name, owner in (("Jesko", "John"), ("Regera", "Alice")):
            car = await Node.init(schema=TestKind.CAR, db=db)
            await car.new(
                db=db,
                name=car_name,
                color="Red",
                description="A mid-engine sports car",
                owner=persons[owner],
                manufacturer=koenigsegg,
            )
            await car.save(db=db)

        repo_path, repo_name = car_dealership_copy
        FileRepo(name=repo_name, local_repo_base_path=repo_path, sources_directory=git_repos_source_dir_module_scope)
        repository_name = "dealership-selective-checks"
        repository = await client.create(
            kind=InfrahubKind.REPOSITORY,
            data={"name": repository_name, "location": f"{git_repos_source_dir_module_scope}/{repo_name}"},
        )
        await repository.save()
        targeted = await client.get(kind=CoreCheckDefinition, name__value=TARGETED_DEFINITION)
        global_check = await client.get(kind=CoreCheckDefinition, name__value=GLOBAL_DEFINITION)
        return Dataset(
            repository_id=repository.id,
            repository_name=repository_name,
            people_id=people.id,
            person_ids={name: person.id for name, person in persons.items()},
            targeted_id=targeted.id,
            global_id=global_check.id,
        )

    @staticmethod
    async def read_instances(
        client: InfrahubClient, definition_id: str, branch: str
    ) -> dict[str | None, CoreCheckInstance]:
        instances = await client.filters(
            kind=CoreCheckInstance,
            definition__ids=[definition_id],
            branch=branch,
            include=["subscriber_of_groups"],
            populate_store=False,
        )
        return {instance.object.id: instance for instance in instances}

    @staticmethod
    async def new_proposed_change(db: InfrahubDatabase, client: InfrahubClient, branch_name: str) -> str:
        await client.branch.create(branch_name=branch_name, sync_with_git=True)
        proposed_change = await Node.init(schema=InfrahubKind.PROPOSEDCHANGE, db=db)
        await proposed_change.new(db=db, name=branch_name, source_branch=branch_name, destination_branch="main")
        await proposed_change.save(db=db)
        return proposed_change.id

    @staticmethod
    async def run_user_checks(client: InfrahubClient, proposed_change_id: str) -> None:
        """Retry the user checks of the proposed change, which runs its pipeline in this process."""
        await client.execute_graphql(query=RUN_USER_CHECKS, variables={"proposed_change": proposed_change_id})

    @staticmethod
    async def cache_diff_summary(db: InfrahubDatabase, client: InfrahubClient, branch_name: str) -> uuid.UUID:
        """Update the diff of the branch and cache its summary under a new pipeline ID, as the pipeline does."""
        default_branch = await registry.get_branch(db=db, branch="main")
        source_branch = await registry.get_branch(db=db, branch=branch_name)
        diff_coordinator = await get_component_registry().get_component(DiffCoordinator, db=db, branch=source_branch)
        await diff_coordinator.update_branch_diff(base_branch=default_branch, diff_branch=source_branch)
        pipeline_id = uuid.uuid4()
        diff_summary = await client.get_diff_summary(branch=branch_name)
        await set_diff_summary_cache(pipeline_id=pipeline_id, diff_summary=diff_summary, cache=await get_cache())
        return pipeline_id

    async def run_user_checks_with_file_changes(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        context: InfrahubContext,
        dataset: Dataset,
        proposed_change_id: str,
        branch_name: str,
        files_changed: list[str],
        pipeline_id: uuid.UUID | None = None,
    ) -> None:
        """Run the user check selection with a file diff of the repository, as a branch that commits those files has.

        Args:
            pipeline_id: Pipeline whose cached diff summary the run reads; a new one is cached when omitted.

        """
        if pipeline_id is None:
            pipeline_id = await self.cache_diff_summary(db=db, client=client, branch_name=branch_name)
        repository = await client.get(kind=InfrahubKind.REPOSITORY, id=dataset.repository_id, branch=branch_name)
        await request_proposed_change_user_checks(
            model=RequestProposedChangeUserChecks(
                proposed_change=proposed_change_id,
                source_branch=branch_name,
                source_branch_sync_with_git=True,
                destination_branch="main",
                branch_diff=ProposedChangeBranchDiff(
                    pipeline_id=pipeline_id,
                    repositories=[
                        ProposedChangeRepository(
                            repository_id=dataset.repository_id,
                            repository_name=dataset.repository_name,
                            read_only=False,
                            internal_status=RepositoryInternalStatus.ACTIVE.value,
                            source_branch=branch_name,
                            destination_branch="main",
                            source_commit=repository.commit.value,
                            destination_commit=repository.commit.value,
                            files_changed=files_changed,
                        )
                    ],
                ),
            ),
            context=context,
        )

    @staticmethod
    async def read_results(client: InfrahubClient, proposed_change_id: str, definition_id: str) -> dict[str, str]:
        """Return the conclusion of each result of the definition's validator, by name; empty without a validator."""
        validators = await client.filters(
            kind=CoreUserValidator, proposed_change__ids=[proposed_change_id], check_definition__ids=[definition_id]
        )
        if not validators:
            return {}
        assert len(validators) == 1
        results = await client.filters(kind=CoreStandardCheck, validator__ids=[validators[0].id])
        pairs = [(result.name.value or "", result.conclusion.value) for result in results]
        conclusions = dict(pairs)
        assert len(conclusions) == len(pairs), f"More than one result with the same name: {sorted(pairs)}"
        return conclusions

    @staticmethod
    async def set_person_age(client: InfrahubClient, branch: str, person_id: str, age: int) -> None:
        person = await client.get(kind=TestKind.PERSON, id=person_id, branch=branch)
        person.age.value = age
        await person.save()

    async def test_baseline_on_the_default_branch(self, client: InfrahubClient, dataset: Dataset) -> None:
        targeted = await self.read_instances(client=client, definition_id=dataset.targeted_id, branch="main")
        global_instances = await self.read_instances(client=client, definition_id=dataset.global_id, branch="main")

        assert sorted(targeted, key=str) == sorted(dataset.person_ids[name] for name in MEMBERS)
        assert all(instance.subscriber_of_groups.peers for instance in targeted.values())
        assert list(global_instances) == [None]

    async def test_change_to_one_root_member_runs_that_member_only(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        infrahub_context: InfrahubContext,
        dataset: Dataset,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        branch = f"selective-one-member-{uuid.uuid4().hex[:8]}"
        proposed_change_id = await self.new_proposed_change(db=db, client=client, branch_name=branch)
        await self.set_person_age(client=client, branch=branch, person_id=dataset.person_ids["Jane"], age=31)
        main_before = await self.read_instances(client=client, definition_id=dataset.targeted_id, branch="main")

        with caplog.at_level(logging.INFO, logger=FLOW_RUN_LOGGER):
            await self.run_user_checks(client=client, proposed_change_id=proposed_change_id)

        assert await self.read_results(
            client=client, proposed_change_id=proposed_change_id, definition_id=dataset.targeted_id
        ) == {"Jane": ValidatorConclusion.SUCCESS.value}
        assert (
            await self.read_results(
                client=client, proposed_change_id=proposed_change_id, definition_id=dataset.global_id
            )
            == {}
        )
        messages = flow_messages(caplog)
        assert run_reasons(messages) == {"Jane": MemberRunReason.IMPACTED.value}
        assert f"1 member ran: {IMPACTED_DETAIL}. 2 did not run: {NOT_IMPACTED_DETAIL}" in messages
        assert f"The check definition {GLOBAL_DEFINITION} did not run: {NOT_SELECTED_DETAIL}" in messages

        branch_instances = await self.read_instances(client=client, definition_id=dataset.targeted_id, branch=branch)
        main_after = await self.read_instances(client=client, definition_id=dataset.targeted_id, branch="main")
        jane_id = dataset.person_ids["Jane"]
        assert {member_id: instance.last_run_at.value for member_id, instance in main_after.items()} == {
            member_id: instance.last_run_at.value for member_id, instance in main_before.items()
        }
        branch_run_at = branch_instances[jane_id].last_run_at.value
        main_run_at = main_after[jane_id].last_run_at.value
        assert branch_run_at is not None
        assert main_run_at is not None
        assert branch_run_at > main_run_at
        for member_id in (dataset.person_ids["John"], dataset.person_ids["Bob"]):
            assert branch_instances[member_id].last_run_at.value == main_after[member_id].last_run_at.value

        query = await client.get(kind=CoreGraphQLQuery, name__value=TARGETED_QUERY, branch=branch)
        branch_groups = await client.filters(
            kind=CoreGraphQLQueryGroup, query__ids=[query.id], branch=branch, include=["subscribers"]
        )
        main_groups = await client.filters(
            kind=CoreGraphQLQueryGroup, query__ids=[query.id], branch="main", include=["subscribers"]
        )
        branch_subscribers = {peer.id for group in branch_groups for peer in group.subscribers.peers}
        main_subscribers = {peer.id for group in main_groups for peer in group.subscribers.peers}
        assert branch_subscribers == {instance.id for instance in branch_instances.values()}
        assert main_subscribers == {instance.id for instance in main_after.values()}

        artifact_targets = await self.regenerated_artifact_targets(
            db=db, client=client, context=infrahub_context, proposed_change_id=proposed_change_id, branch=branch
        )
        assert artifact_targets == {"Jane"}

    async def regenerated_artifact_targets(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        context: InfrahubContext,
        proposed_change_id: str,
        branch: str,
    ) -> set[str]:
        """Validate the artifacts of the proposed change for the artifact definition that reads the same root node."""
        response = await client.execute_graphql(query=GATHER_ARTIFACT_DEFINITIONS, branch_name=branch)
        definitions = parse_artifact_definitions(definitions=response[InfrahubKind.ARTIFACTDEFINITION]["edges"])
        definition = next(item for item in definitions if item.definition_name == ARTIFACT_DEFINITION)
        await validate_artifacts_generation(
            model=RequestArtifactDefinitionCheck(
                artifact_definition=definition,
                branch_diff=ProposedChangeBranchDiff(
                    pipeline_id=await self.cache_diff_summary(db=db, client=client, branch_name=branch)
                ),
                proposed_change=proposed_change_id,
                source_branch=branch,
                source_branch_sync_with_git=True,
                destination_branch="main",
            ),
            context=context,
        )
        validators = await client.filters(kind=CoreArtifactValidator, proposed_change__ids=[proposed_change_id])
        checks = await client.filters(kind=CoreArtifactCheck, validator__ids=[validator.id for validator in validators])
        prefix = artifact_check_name(artifact_name=definition.artifact_name, target_name="")
        return {check.name.value.removeprefix(prefix) for check in checks}

    @staticmethod
    async def validator_conclusion(client: InfrahubClient, proposed_change_id: str, definition_id: str) -> str:
        validators = await client.filters(
            kind=CoreUserValidator, proposed_change__ids=[proposed_change_id], check_definition__ids=[definition_id]
        )
        assert len(validators) == 1
        return validators[0].conclusion.value

    async def test_member_without_check_instance_or_subscription_runs(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        dataset: Dataset,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        branch = f"selective-no-instance-{uuid.uuid4().hex[:8]}"
        proposed_change_id = await self.new_proposed_change(db=db, client=client, branch_name=branch)
        instances = await self.read_instances(client=client, definition_id=dataset.targeted_id, branch=branch)
        bob_instance = instances[dataset.person_ids["Bob"]]
        john_instance = instances[dataset.person_ids["John"]]
        await bob_instance.delete()
        john_groups = [peer.id for peer in john_instance.subscriber_of_groups.peers]
        assert len(john_groups) == 1
        await client.execute_graphql(
            query=REMOVE_SUBSCRIBER,
            variables={"group": john_groups[0], "subscriber": john_instance.id},
            branch_name=branch,
        )

        with caplog.at_level(logging.INFO, logger=FLOW_RUN_LOGGER):
            await self.run_user_checks(client=client, proposed_change_id=proposed_change_id)

        assert await self.read_results(
            client=client, proposed_change_id=proposed_change_id, definition_id=dataset.targeted_id
        ) == {"Bob": ValidatorConclusion.SUCCESS.value, "John": ValidatorConclusion.SUCCESS.value}
        messages = flow_messages(caplog)
        assert run_reasons(messages) == {
            "Bob": MemberRunReason.NO_CHECK_INSTANCE.value,
            "John": MemberRunReason.NO_SUBSCRIPTION.value,
        }
        assert f"1 member of {TARGETED_DEFINITION} have no check instance on this branch" in messages
        assert f"1 member of {TARGETED_DEFINITION} have a check instance without a subscription" in messages
        summaries = [message for message in messages if message.startswith("2 members ran: ")]
        assert len(summaries) == 1
        ran, not_run = summaries[0].removeprefix("2 members ran: ").split(". ")
        assert set(ran.split(", ")) == {f"1 {NO_CHECK_INSTANCE_DETAIL}", f"1 {NO_SUBSCRIPTION_DETAIL}"}
        assert not_run == f"1 did not run: {NOT_IMPACTED_DETAIL}"

        branch_instances = await self.read_instances(client=client, definition_id=dataset.targeted_id, branch=branch)
        main_instances = await self.read_instances(client=client, definition_id=dataset.targeted_id, branch="main")
        assert sorted(branch_instances, key=str) == sorted(dataset.person_ids[name] for name in MEMBERS)
        assert branch_instances[dataset.person_ids["Bob"]].id != bob_instance.id
        assert main_instances[dataset.person_ids["Bob"]].id == bob_instance.id

    async def test_definitions_without_fingerprint_or_query_run_every_member(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        dataset: Dataset,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        branch = f"selective-no-fingerprint-{uuid.uuid4().hex[:8]}"
        proposed_change_id = await self.new_proposed_change(db=db, client=client, branch_name=branch)
        targeted = await client.get(kind=CoreCheckDefinition, id=dataset.targeted_id, branch=branch)
        targeted.fingerprint.value = None
        await targeted.save()
        without_query = await client.create(
            kind=CoreCheckDefinition,
            branch=branch,
            data={
                "name": "owner_age_without_query",
                "file_path": CHECK_FILE,
                "class_name": "Check",
                "parameters": {"owner": "name__value"},
                "targets": dataset.people_id,
                "repository": dataset.repository_id,
            },
        )
        await without_query.save()

        await self.run_user_checks(client=client, proposed_change_id=proposed_change_id)
        with caplog.at_level(logging.INFO, logger=FLOW_RUN_LOGGER):
            await self.run_user_checks(client=client, proposed_change_id=proposed_change_id)

        every_member = dict.fromkeys(MEMBERS, ValidatorConclusion.SUCCESS.value)
        assert (
            await self.read_results(
                client=client, proposed_change_id=proposed_change_id, definition_id=dataset.targeted_id
            )
            == every_member
        )
        assert (
            await self.read_results(
                client=client, proposed_change_id=proposed_change_id, definition_id=without_query.id
            )
            == every_member
        )
        messages = flow_messages(caplog)
        assert f"The check definition {TARGETED_DEFINITION} has no fingerprint, so every member runs" in messages
        assert "The check definition owner_age_without_query has no query, so every member runs" in messages
        assert f"3 members ran: {NO_FINGERPRINT_DETAIL}" in messages
        assert f"3 members ran: {NO_QUERY_DETAIL}" in messages

    @pytest.mark.parametrize("case", EVERY_MEMBER_CASES, ids=lambda case: case.name)
    async def test_change_to_an_input_of_the_definition_runs_every_member(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        infrahub_context: InfrahubContext,
        dataset: Dataset,
        caplog: pytest.LogCaptureFixture,
        case: EveryMemberCase,
    ) -> None:
        branch = f"selective-{case.name.replace('_', '-')}-{uuid.uuid4().hex[:8]}"
        proposed_change_id = await self.new_proposed_change(db=db, client=client, branch_name=branch)
        if case.change_query:
            query = await client.get(kind=CoreGraphQLQuery, name__value=TARGETED_QUERY, branch=branch)
            query.description.value = "The age of an owner and the number of cars"
            await query.save()
        if case.change_definition:
            targeted = await client.get(kind=CoreCheckDefinition, id=dataset.targeted_id, branch=branch)
            targeted.timeout.value += 1
            await targeted.save()

        with caplog.at_level(logging.INFO, logger=FLOW_RUN_LOGGER):
            await self.run_user_checks_with_file_changes(
                db=db,
                client=client,
                context=infrahub_context,
                dataset=dataset,
                proposed_change_id=proposed_change_id,
                branch_name=branch,
                files_changed=case.files_changed,
            )

        assert await self.read_results(
            client=client, proposed_change_id=proposed_change_id, definition_id=dataset.targeted_id
        ) == dict.fromkeys(MEMBERS, ValidatorConclusion.SUCCESS.value)
        messages = flow_messages(caplog)
        assert run_reasons(messages) == dict.fromkeys(MEMBERS, MemberRunReason.EVERY_MEMBER.value)
        assert f"3 members ran: {EVERY_MEMBER_DETAIL}" in messages

    async def test_unrelated_file_change_runs_no_member(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        infrahub_context: InfrahubContext,
        dataset: Dataset,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        branch = f"selective-unrelated-file-{uuid.uuid4().hex[:8]}"
        proposed_change_id = await self.new_proposed_change(db=db, client=client, branch_name=branch)

        with caplog.at_level(logging.INFO, logger=FLOW_RUN_LOGGER):
            await self.run_user_checks_with_file_changes(
                db=db,
                client=client,
                context=infrahub_context,
                dataset=dataset,
                proposed_change_id=proposed_change_id,
                branch_name=branch,
                files_changed=[UNRELATED_FILE],
            )

        messages = flow_messages(caplog)
        assert run_reasons(messages) == {}
        assert f"The check definition {TARGETED_DEFINITION} did not run: {NOT_SELECTED_DETAIL}" in messages
        assert f"The check definition {GLOBAL_DEFINITION} did not run: {NOT_SELECTED_DETAIL}" in messages

    async def test_commit_import_runs_every_member_of_a_definition_without_watch(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        dataset: Dataset,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """An import of a commit on the branch writes a new fingerprint for a definition without watch."""
        branch = f"selective-commit-import-{uuid.uuid4().hex[:8]}"
        proposed_change_id = await self.new_proposed_change(db=db, client=client, branch_name=branch)
        global_check = await client.get(kind=CoreCheckDefinition, id=dataset.global_id, branch=branch)
        global_check.fingerprint.value = "fingerprint-of-the-imported-commit"
        await global_check.save()

        with caplog.at_level(logging.INFO, logger=FLOW_RUN_LOGGER):
            await self.run_user_checks(client=client, proposed_change_id=proposed_change_id)

        assert await self.read_results(
            client=client, proposed_change_id=proposed_change_id, definition_id=dataset.global_id
        ) == {GLOBAL_DEFINITION: ValidatorConclusion.SUCCESS.value}
        messages = flow_messages(caplog)
        assert run_reasons(messages) == {GLOBAL_DEFINITION: MemberRunReason.EVERY_MEMBER.value}
        assert f"1 member ran: {EVERY_MEMBER_DETAIL}" in messages
        assert f"The check definition {TARGETED_DEFINITION} did not run: {NOT_SELECTED_DETAIL}" in messages

    async def test_global_check_runs_when_its_query_reads_a_changed_kind(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        dataset: Dataset,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        branch = f"selective-global-impacted-{uuid.uuid4().hex[:8]}"
        proposed_change_id = await self.new_proposed_change(db=db, client=client, branch_name=branch)
        jesko = await client.get(kind=TestKind.CAR, name__value="Jesko", branch=branch)
        jesko.description.value = "A limited production mid-engine sports car"
        await jesko.save()

        with caplog.at_level(logging.INFO, logger=FLOW_RUN_LOGGER):
            await self.run_user_checks(client=client, proposed_change_id=proposed_change_id)

        assert await self.read_results(
            client=client, proposed_change_id=proposed_change_id, definition_id=dataset.global_id
        ) == {GLOBAL_DEFINITION: ValidatorConclusion.SUCCESS.value}
        messages = flow_messages(caplog)
        assert run_reasons(messages) == {GLOBAL_DEFINITION: MemberRunReason.IMPACTED.value}
        assert f"1 member ran: {IMPACTED_DETAIL}" in messages

    async def test_global_check_without_check_instance_runs_then_loses_its_validator(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        dataset: Dataset,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        branch = f"selective-global-instance-{uuid.uuid4().hex[:8]}"
        proposed_change_id = await self.new_proposed_change(db=db, client=client, branch_name=branch)
        instances = await self.read_instances(client=client, definition_id=dataset.global_id, branch=branch)
        await instances[None].delete()
        await self.set_person_age(client=client, branch=branch, person_id=dataset.person_ids["Bob"], age=41)

        with caplog.at_level(logging.INFO, logger=FLOW_RUN_LOGGER):
            await self.run_user_checks(client=client, proposed_change_id=proposed_change_id)

        assert await self.read_results(
            client=client, proposed_change_id=proposed_change_id, definition_id=dataset.global_id
        ) == {GLOBAL_DEFINITION: ValidatorConclusion.SUCCESS.value}
        first_messages = flow_messages(caplog)
        assert run_reasons(first_messages) == {
            GLOBAL_DEFINITION: MemberRunReason.NO_CHECK_INSTANCE.value,
            "Bob": MemberRunReason.IMPACTED.value,
        }
        assert f"The global check {GLOBAL_DEFINITION} has no check instance on this branch" in first_messages
        validators = await client.filters(
            kind=CoreUserValidator, proposed_change__ids=[proposed_change_id], check_definition__ids=[dataset.global_id]
        )
        assert len(validators) == 1

        caplog.clear()
        with caplog.at_level(logging.INFO, logger=FLOW_RUN_LOGGER):
            await self.run_user_checks(client=client, proposed_change_id=proposed_change_id)

        assert (
            await self.read_results(
                client=client, proposed_change_id=proposed_change_id, definition_id=dataset.global_id
            )
            == {}
        )
        second_messages = flow_messages(caplog)
        assert run_reasons(second_messages) == {"Bob": MemberRunReason.IMPACTED.value}
        assert f"The check definition {GLOBAL_DEFINITION} did not run: {NOT_SELECTED_DETAIL}" in second_messages
        assert f"The validator {validators[0].id} will be deleted: {NOT_SELECTED_DETAIL}" in second_messages

    async def test_member_added_to_the_target_group_keeps_its_failed_result(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        dataset: Dataset,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        branch = f"selective-added-member-{uuid.uuid4().hex[:8]}"
        proposed_change_id = await self.new_proposed_change(db=db, client=client, branch_name=branch)
        people = await client.get(kind=InfrahubKind.STANDARDGROUP, id=dataset.people_id, branch=branch)
        await people.members.fetch()
        people.members.add(dataset.person_ids["Alice"])
        await people.save()

        with caplog.at_level(logging.INFO, logger=FLOW_RUN_LOGGER):
            await self.run_user_checks(client=client, proposed_change_id=proposed_change_id)

        assert await self.read_results(
            client=client, proposed_change_id=proposed_change_id, definition_id=dataset.targeted_id
        ) == {"Alice": ValidatorConclusion.FAILURE.value}
        first_messages = flow_messages(caplog)
        assert run_reasons(first_messages) == {"Alice": MemberRunReason.NO_CHECK_INSTANCE.value}

        caplog.clear()
        with caplog.at_level(logging.INFO, logger=FLOW_RUN_LOGGER):
            await self.run_user_checks(client=client, proposed_change_id=proposed_change_id)

        assert await self.read_results(
            client=client, proposed_change_id=proposed_change_id, definition_id=dataset.targeted_id
        ) == {"Alice": ValidatorConclusion.FAILURE.value}
        second_messages = flow_messages(caplog)
        assert run_reasons(second_messages) == {"Alice": MemberRunReason.IMPACTED.value}
        assert f"The branch adds 1 member to the target group of {TARGETED_DEFINITION}" in second_messages
        assert f"1 member ran: {ADDED_TO_TARGET_GROUP_DETAIL}. 3 did not run: {NOT_IMPACTED_DETAIL}" in second_messages
        assert (
            await self.validator_conclusion(
                client=client, proposed_change_id=proposed_change_id, definition_id=dataset.targeted_id
            )
            == ValidatorConclusion.FAILURE.value
        )

    async def test_older_pipeline_run_finishing_last_keeps_the_failure_of_a_newer_run(
        self, db: InfrahubDatabase, client: InfrahubClient, infrahub_context: InfrahubContext, dataset: Dataset
    ) -> None:
        branch = f"selective-older-run-last-{uuid.uuid4().hex[:8]}"
        proposed_change_id = await self.new_proposed_change(db=db, client=client, branch_name=branch)
        await self.set_person_age(client=client, branch=branch, person_id=dataset.person_ids["Jane"], age=31)
        older_pipeline_id = await self.cache_diff_summary(db=db, client=client, branch_name=branch)

        await self.set_person_age(client=client, branch=branch, person_id=dataset.person_ids["John"], age=16)
        await self.run_user_checks(client=client, proposed_change_id=proposed_change_id)
        assert await self.read_results(
            client=client, proposed_change_id=proposed_change_id, definition_id=dataset.targeted_id
        ) == {"Jane": ValidatorConclusion.SUCCESS.value, "John": ValidatorConclusion.FAILURE.value}

        await self.run_user_checks_with_file_changes(
            db=db,
            client=client,
            context=infrahub_context,
            dataset=dataset,
            proposed_change_id=proposed_change_id,
            branch_name=branch,
            files_changed=[],
            pipeline_id=older_pipeline_id,
        )

        with pytest.raises(GraphQLError, match="Unable to merge proposed change containing failing checks"):
            await client.execute_graphql(query=MERGE_PROPOSED_CHANGE, variables={"proposed_change": proposed_change_id})
        results = await self.read_results(
            client=client, proposed_change_id=proposed_change_id, definition_id=dataset.targeted_id
        )
        assert results["John"] == ValidatorConclusion.FAILURE.value
