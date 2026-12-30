from __future__ import annotations

import logging
import shutil
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from infrahub_sdk.protocols import CoreCheckDefinition, CoreCheckInstance, CoreStandardCheck, CoreUserValidator

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.context import BranchContext, InfrahubContext
from infrahub.core.constants import InfrahubKind, ValidatorConclusion
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.proposed_change.constants import ProposedChangeState
from infrahub.proposed_change.models import RequestUserCheckValidatorDeletion
from infrahub.proposed_change.tasks import validate_user_check_definition
from infrahub.utils import get_fixtures_dir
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
FLOW_RUN_LOGGER = "prefect.flow_runs"
MEMBERS = ("Alice", "Bob", "Jane", "John")
SHARED_LABEL = "Max"

RUN_USER_CHECKS = """
mutation RunUserChecks($proposed_change: String!) {
    CoreProposedChangeRunCheck(data: {id: $proposed_change, check_type: USER}) {
        ok
    }
}
"""

MERGE_PROPOSED_CHANGE = """
mutation MergeProposedChange($proposed_change: String!) {
    CoreProposedChangeMerge(data: {id: $proposed_change}) {
        ok
    }
}
"""


@dataclass(frozen=True)
class Dataset:
    repository_id: str
    people_id: str
    person_ids: dict[str, str]
    targeted_id: str


@dataclass(frozen=True)
class StoredResult:
    result_id: str
    name: str
    conclusion: str
    check_instance_id: str | None


def flow_messages(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [record.getMessage() for record in caplog.records if record.name == FLOW_RUN_LOGGER]


def car_schema_with_unique_person_names() -> SchemaRoot:
    """The car schema, with person names unique so a query filtered by name selects one member as its root node."""
    schema = CAR_SCHEMA.model_copy(deep=True)
    for node in schema.nodes:
        if node.kind == TestKind.PERSON:
            node.get_attribute(name="name").unique = True
    return schema


class TestUserCheckCleanup(TestInfrahubApp):
    @pytest.fixture(scope="class")
    def car_dealership_copy(self) -> Generator[tuple[Path, str]]:
        """Copies the car-dealership repository under a name that no other test module imports."""
        source_folder = Path(get_fixtures_dir(), "repos", "car-dealership")
        new_folder_name = "car-dealership-check-cleanup"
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
    async def dataset(
        self,
        db: InfrahubDatabase,
        initialize_registry: None,
        git_repos_source_dir_module_scope: Path,
        client: InfrahubClient,
        bus_simulator: BusSimulator,
        car_dealership_copy: tuple[Path, str],
    ) -> Dataset:
        """Four members in the target group, where Alice fails because she owns a car at 16, and Eve outside it."""
        await load_schema(db, schema=car_schema_with_unique_person_names())
        koenigsegg = await Node.init(schema=TestKind.MANUFACTURER, db=db)
        await koenigsegg.new(db=db, name="Koenigsegg")
        await koenigsegg.save(db=db)
        persons: dict[str, Node] = {}
        for name, age in (("John", 25), ("Jane", 30), ("Bob", 40), ("Alice", 16), ("Eve", 50)):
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
        repository = await client.create(
            kind=InfrahubKind.REPOSITORY,
            data={"name": "dealership-check-cleanup", "location": f"{git_repos_source_dir_module_scope}/{repo_name}"},
        )
        await repository.save()
        targeted = await client.get(kind=CoreCheckDefinition, name__value=TARGETED_DEFINITION)
        return Dataset(
            repository_id=repository.id,
            people_id=people.id,
            person_ids={name: person.id for name, person in persons.items()},
            targeted_id=targeted.id,
        )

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
    async def set_person_age(client: InfrahubClient, branch: str, person_id: str, age: int) -> None:
        person = await client.get(kind=TestKind.PERSON, id=person_id, branch=branch)
        person.age.value = age
        await person.save()

    @staticmethod
    async def find_validator(client: InfrahubClient, proposed_change_id: str, definition_id: str) -> CoreUserValidator:
        validators = await client.filters(
            kind=CoreUserValidator, proposed_change__ids=[proposed_change_id], check_definition__ids=[definition_id]
        )
        assert len(validators) == 1
        return validators[0]

    @staticmethod
    async def validator_ids(client: InfrahubClient, proposed_change_id: str, definition_id: str) -> list[str]:
        validators = await client.filters(
            kind=CoreUserValidator, proposed_change__ids=[proposed_change_id], check_definition__ids=[definition_id]
        )
        return [validator.id for validator in validators]

    @staticmethod
    async def read_results(client: InfrahubClient, validator_id: str) -> list[StoredResult]:
        results = await client.filters(kind=CoreStandardCheck, validator__ids=[validator_id])
        return sorted(
            (
                StoredResult(
                    result_id=result.id,
                    name=result.name.value or "",
                    conclusion=result.conclusion.value,
                    check_instance_id=result.check_instance_id.value or None,
                )
                for result in results
            ),
            key=lambda result: (result.name, result.check_instance_id or ""),
        )

    @staticmethod
    async def conclusions(client: InfrahubClient, validator_id: str) -> dict[str, str]:
        results = await client.filters(kind=CoreStandardCheck, validator__ids=[validator_id])
        pairs = [(result.name.value or "", result.conclusion.value) for result in results]
        conclusions = dict(pairs)
        assert len(conclusions) == len(pairs), f"More than one result with the same name: {sorted(pairs)}"
        return conclusions

    @staticmethod
    async def instance_ids(client: InfrahubClient, definition_id: str, branch: str) -> dict[str | None, str]:
        instances = await client.filters(
            kind=CoreCheckInstance, definition__ids=[definition_id], branch=branch, populate_store=False
        )
        return {instance.object.id: instance.id for instance in instances}

    @staticmethod
    async def create_result_from_before_the_upgrade(
        client: InfrahubClient, dataset: Dataset, validator_id: str, name: str
    ) -> str:
        """Store a failed result without a check instance ID, as the previous release wrote it."""
        result = await client.create(
            kind=CoreStandardCheck,
            data={
                "name": name,
                "origin": dataset.repository_id,
                "kind": "CheckDefinition",
                "validator": validator_id,
                "conclusion": ValidatorConclusion.FAILURE.value,
                "severity": "critical",
            },
        )
        await result.save()
        return result.id

    async def test_failed_check_instance_on_the_default_branch_adds_no_result(
        self, db: InfrahubDatabase, client: InfrahubClient, dataset: Dataset
    ) -> None:
        main_instances = await client.filters(
            kind=CoreCheckInstance, definition__ids=[dataset.targeted_id], branch="main", populate_store=False
        )
        main_conclusions = {instance.object.id: instance.conclusion.value for instance in main_instances}
        assert main_conclusions[dataset.person_ids["Alice"]] == ValidatorConclusion.FAILURE.value

        branch = f"cleanup-default-failure-{uuid.uuid4().hex[:8]}"
        proposed_change_id = await self.new_proposed_change(db=db, client=client, branch_name=branch)
        await self.set_person_age(client=client, branch=branch, person_id=dataset.person_ids["Jane"], age=31)

        await self.run_user_checks(client=client, proposed_change_id=proposed_change_id)

        validator = await self.find_validator(
            client=client, proposed_change_id=proposed_change_id, definition_id=dataset.targeted_id
        )
        assert await self.conclusions(client=client, validator_id=validator.id) == {
            "Jane": ValidatorConclusion.SUCCESS.value
        }
        assert validator.conclusion.value == ValidatorConclusion.SUCCESS.value

    async def test_reverted_member_loses_its_result_and_the_merge_is_accepted(
        self, db: InfrahubDatabase, client: InfrahubClient, dataset: Dataset, caplog: pytest.LogCaptureFixture
    ) -> None:
        branch = f"cleanup-revert-{uuid.uuid4().hex[:8]}"
        proposed_change_id = await self.new_proposed_change(db=db, client=client, branch_name=branch)
        await self.set_person_age(client=client, branch=branch, person_id=dataset.person_ids["John"], age=16)

        await self.run_user_checks(client=client, proposed_change_id=proposed_change_id)

        validator = await self.find_validator(
            client=client, proposed_change_id=proposed_change_id, definition_id=dataset.targeted_id
        )
        assert await self.conclusions(client=client, validator_id=validator.id) == {
            "John": ValidatorConclusion.FAILURE.value
        }

        await self.set_person_age(client=client, branch=branch, person_id=dataset.person_ids["John"], age=25)
        await self.set_person_age(client=client, branch=branch, person_id=dataset.person_ids["Jane"], age=31)
        with caplog.at_level(logging.INFO, logger=FLOW_RUN_LOGGER):
            await self.run_user_checks(client=client, proposed_change_id=proposed_change_id)

        kept = await self.find_validator(
            client=client, proposed_change_id=proposed_change_id, definition_id=dataset.targeted_id
        )
        assert kept.id == validator.id
        assert kept.conclusion.value == ValidatorConclusion.SUCCESS.value
        assert await self.conclusions(client=client, validator_id=validator.id) == {
            "Jane": ValidatorConclusion.SUCCESS.value
        }
        assert "Deleted the result 'John': its member was not selected" in flow_messages(caplog)

        caplog.clear()
        await self.set_person_age(client=client, branch=branch, person_id=dataset.person_ids["Jane"], age=30)
        with caplog.at_level(logging.INFO, logger=FLOW_RUN_LOGGER):
            await self.run_user_checks(client=client, proposed_change_id=proposed_change_id)

        assert (
            await self.validator_ids(
                client=client, proposed_change_id=proposed_change_id, definition_id=dataset.targeted_id
            )
            == []
        )
        messages = flow_messages(caplog)
        assert "0 members ran. 4 did not run: not impacted" in messages
        assert (
            f"Deleted the validator {validator.id} of the check definition {dataset.targeted_id} and its results: "
            f"no member of {TARGETED_DEFINITION} runs"
        ) in messages

        await client.execute_graphql(query=MERGE_PROPOSED_CHANGE, variables={"proposed_change": proposed_change_id})

        proposed_change = await client.get(kind=InfrahubKind.PROPOSEDCHANGE, id=proposed_change_id)
        assert proposed_change.state.value == ProposedChangeState.MERGED.value

    async def test_definition_selected_with_no_member_run_loses_its_validator(
        self, db: InfrahubDatabase, client: InfrahubClient, dataset: Dataset, caplog: pytest.LogCaptureFixture
    ) -> None:
        branch = f"cleanup-no-member-{uuid.uuid4().hex[:8]}"
        proposed_change_id = await self.new_proposed_change(db=db, client=client, branch_name=branch)
        await self.set_person_age(client=client, branch=branch, person_id=dataset.person_ids["Jane"], age=31)
        await self.run_user_checks(client=client, proposed_change_id=proposed_change_id)
        validator = await self.find_validator(
            client=client, proposed_change_id=proposed_change_id, definition_id=dataset.targeted_id
        )

        await self.set_person_age(client=client, branch=branch, person_id=dataset.person_ids["Jane"], age=30)
        await self.set_person_age(client=client, branch=branch, person_id=dataset.person_ids["Eve"], age=51)
        with caplog.at_level(logging.INFO, logger=FLOW_RUN_LOGGER):
            await self.run_user_checks(client=client, proposed_change_id=proposed_change_id)

        assert (
            await self.validator_ids(
                client=client, proposed_change_id=proposed_change_id, definition_id=dataset.targeted_id
            )
            == []
        )
        messages = flow_messages(caplog)
        assert "0 members ran. 4 did not run: not impacted" in messages
        assert (
            f"Deleted the validator {validator.id} of the check definition {dataset.targeted_id} and its results: "
            f"no member of {TARGETED_DEFINITION} runs"
        ) in messages

    async def test_results_of_unselected_and_former_members_are_deleted(
        self, db: InfrahubDatabase, client: InfrahubClient, dataset: Dataset, caplog: pytest.LogCaptureFixture
    ) -> None:
        branch = f"cleanup-former-member-{uuid.uuid4().hex[:8]}"
        proposed_change_id = await self.new_proposed_change(db=db, client=client, branch_name=branch)
        await self.set_person_age(client=client, branch=branch, person_id=dataset.person_ids["John"], age=26)
        await self.set_person_age(client=client, branch=branch, person_id=dataset.person_ids["Jane"], age=31)
        await self.run_user_checks(client=client, proposed_change_id=proposed_change_id)
        validator = await self.find_validator(
            client=client, proposed_change_id=proposed_change_id, definition_id=dataset.targeted_id
        )
        assert await self.conclusions(client=client, validator_id=validator.id) == {
            "Jane": ValidatorConclusion.SUCCESS.value,
            "John": ValidatorConclusion.SUCCESS.value,
        }
        await self.create_result_from_before_the_upgrade(
            client=client, dataset=dataset, validator_id=validator.id, name="Bob"
        )
        await self.create_result_from_before_the_upgrade(
            client=client, dataset=dataset, validator_id=validator.id, name="Zed"
        )
        people = await client.get(kind=InfrahubKind.STANDARDGROUP, id=dataset.people_id, branch=branch)
        await people.members.fetch()
        people.members.remove(dataset.person_ids["John"])
        await people.save()

        with caplog.at_level(logging.INFO, logger=FLOW_RUN_LOGGER):
            await self.run_user_checks(client=client, proposed_change_id=proposed_change_id)

        assert await self.conclusions(client=client, validator_id=validator.id) == {
            "Jane": ValidatorConclusion.SUCCESS.value
        }
        deletions = [message for message in flow_messages(caplog) if message.startswith("Deleted the result ")]
        assert sorted(deletions) == [
            "Deleted the result 'Bob': it has no check instance",
            "Deleted the result 'John': its member is no longer in the target group",
            "Deleted the result 'Zed': it has no check instance",
        ]

    async def test_members_with_the_same_display_label_get_one_result_each(
        self, db: InfrahubDatabase, client: InfrahubClient, dataset: Dataset, caplog: pytest.LogCaptureFixture
    ) -> None:
        branch = f"cleanup-same-label-{uuid.uuid4().hex[:8]}"
        proposed_change_id = await self.new_proposed_change(db=db, client=client, branch_name=branch)
        await self.set_person_age(client=client, branch=branch, person_id=dataset.person_ids["Jane"], age=31)
        await self.run_user_checks(client=client, proposed_change_id=proposed_change_id)
        validator = await self.find_validator(
            client=client, proposed_change_id=proposed_change_id, definition_id=dataset.targeted_id
        )
        older_result_id = await self.create_result_from_before_the_upgrade(
            client=client, dataset=dataset, validator_id=validator.id, name=SHARED_LABEL
        )
        person = await client.create(
            kind=TestKind.PERSON, branch=branch, data={"name": SHARED_LABEL, "height": 180, "age": 40}
        )
        await person.save()
        tag = await client.create(kind=TestKind.TAG, branch=branch, data={"name": SHARED_LABEL})
        await tag.save()
        people = await client.get(kind=InfrahubKind.STANDARDGROUP, id=dataset.people_id, branch=branch)
        await people.members.fetch()
        people.members.extend([person.id, tag.id])
        await people.save()

        with caplog.at_level(logging.INFO, logger=FLOW_RUN_LOGGER):
            await self.run_user_checks(client=client, proposed_change_id=proposed_change_id)

        instances = await self.instance_ids(client=client, definition_id=dataset.targeted_id, branch=branch)
        results = await self.read_results(client=client, validator_id=validator.id)
        assert older_result_id not in {result.result_id for result in results}
        assert sorted((result.name, result.conclusion, result.check_instance_id or "") for result in results) == sorted(
            [
                ("Jane", ValidatorConclusion.SUCCESS.value, instances[dataset.person_ids["Jane"]]),
                (SHARED_LABEL, ValidatorConclusion.SUCCESS.value, instances[person.id]),
                (SHARED_LABEL, ValidatorConclusion.SUCCESS.value, instances[tag.id]),
            ]
        )
        assert f"Deleted the result '{SHARED_LABEL}': it has no check instance" in flow_messages(caplog)

    async def test_result_from_before_the_upgrade_is_replaced(
        self, db: InfrahubDatabase, client: InfrahubClient, dataset: Dataset, caplog: pytest.LogCaptureFixture
    ) -> None:
        branch = f"cleanup-upgrade-{uuid.uuid4().hex[:8]}"
        proposed_change_id = await self.new_proposed_change(db=db, client=client, branch_name=branch)
        await self.set_person_age(client=client, branch=branch, person_id=dataset.person_ids["Jane"], age=31)
        await self.run_user_checks(client=client, proposed_change_id=proposed_change_id)
        validator = await self.find_validator(
            client=client, proposed_change_id=proposed_change_id, definition_id=dataset.targeted_id
        )
        [current] = await self.read_results(client=client, validator_id=validator.id)
        await client.delete(kind=CoreStandardCheck, id=current.result_id)
        older_result_id = await self.create_result_from_before_the_upgrade(
            client=client, dataset=dataset, validator_id=validator.id, name="Jane"
        )

        with caplog.at_level(logging.INFO, logger=FLOW_RUN_LOGGER):
            await self.run_user_checks(client=client, proposed_change_id=proposed_change_id)

        instances = await self.instance_ids(client=client, definition_id=dataset.targeted_id, branch=branch)
        [result] = await self.read_results(client=client, validator_id=validator.id)
        assert result.result_id != older_result_id
        assert result == StoredResult(
            result_id=result.result_id,
            name="Jane",
            conclusion=ValidatorConclusion.SUCCESS.value,
            check_instance_id=instances[dataset.person_ids["Jane"]],
        )
        assert [message for message in flow_messages(caplog) if message.startswith("Deleted the result ")] == [
            "Deleted the result 'Jane': it has no check instance"
        ]

    async def test_deletion_request_deletes_the_validator_of_a_deleted_definition(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        infrahub_context: InfrahubContext,
        dataset: Dataset,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """Runs last, because a check definition deleted on a branch can no longer be the peer of a new validator."""
        branch = f"cleanup-deleted-definition-{uuid.uuid4().hex[:8]}"
        proposed_change_id = await self.new_proposed_change(db=db, client=client, branch_name=branch)
        await self.set_person_age(client=client, branch=branch, person_id=dataset.person_ids["Jane"], age=31)
        await self.run_user_checks(client=client, proposed_change_id=proposed_change_id)
        validator = await self.find_validator(
            client=client, proposed_change_id=proposed_change_id, definition_id=dataset.targeted_id
        )
        deletion = RequestUserCheckValidatorDeletion(
            check_definition_id=dataset.targeted_id,
            validator_id=validator.id,
            proposed_change=proposed_change_id,
            source_branch=branch,
        )

        with caplog.at_level(logging.INFO, logger=FLOW_RUN_LOGGER):
            await validate_user_check_definition(model=deletion, context=infrahub_context)

        assert (
            await self.validator_ids(
                client=client, proposed_change_id=proposed_change_id, definition_id=dataset.targeted_id
            )
            == []
        )
        assert (
            f"Deleted the validator {validator.id} of the check definition {dataset.targeted_id} and its results: "
            "the proposed change no longer runs this check definition"
        ) in flow_messages(caplog)

        await self.run_user_checks(client=client, proposed_change_id=proposed_change_id)
        validator = await self.find_validator(
            client=client, proposed_change_id=proposed_change_id, definition_id=dataset.targeted_id
        )
        definition = await client.get(kind=CoreCheckDefinition, id=dataset.targeted_id, branch=branch)
        await definition.delete()
        assert (
            await self.validator_ids(
                client=client, proposed_change_id=proposed_change_id, definition_id=dataset.targeted_id
            )
            == []
        )

        caplog.clear()
        with caplog.at_level(logging.INFO, logger=FLOW_RUN_LOGGER):
            await self.run_user_checks(client=client, proposed_change_id=proposed_change_id)
            await validate_user_check_definition(
                model=deletion.model_copy(update={"validator_id": validator.id}), context=infrahub_context
            )

        messages = flow_messages(caplog)
        assert [message for message in messages if "validator" in message] == [
            f"The validator {validator.id} of the check definition {dataset.targeted_id} was already deleted"
        ]
