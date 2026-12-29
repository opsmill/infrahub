from __future__ import annotations

import shutil
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from infrahub_sdk.graphql import Mutation
from infrahub_sdk.protocols import CoreCheckDefinition, CoreCheckInstance, CoreStandardCheck, CoreUserValidator

from infrahub.core.constants import InfrahubKind, ValidatorConclusion
from infrahub.core.node import Node
from infrahub.utils import get_fixtures_dir
from tests.constants import TestKind
from tests.helpers.file_repo import FileRepo
from tests.helpers.schema import CAR_SCHEMA, load_schema
from tests.helpers.test_app import TestInfrahubApp

if TYPE_CHECKING:
    from collections.abc import Generator

    from infrahub_sdk import InfrahubClient

    from infrahub.database import InfrahubDatabase
    from tests.adapters.message_bus import BusSimulator

BRANCH = "feat-x"
TARGETED_DEFINITION = "owner_age_check"


def passed_message(owner: str, number_of_cars: int) -> str:
    return (
        "-----------------------\n"
        f"Message: Check passed for {owner}, owner of {number_of_cars} car(s)\n"
        "Level: INFO\n"
        "-----------------------\n"
        "Message: Check succesfully completed\n"
        "Level: INFO\n"
    )


class TestMutationCheckDefinitionRun(TestInfrahubApp):
    @pytest.fixture(scope="class")
    def car_dealership_copy(self) -> Generator[tuple[Path, str]]:
        """Copies the car-dealership repository under a name that no other test module imports."""
        source_folder = Path(get_fixtures_dir(), "repos", "car-dealership")
        new_folder_name = "car-dealership-check-mutation"
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_path = Path(temp_dir)
            shutil.copytree(source_folder, temp_path / new_folder_name)
            yield temp_path, new_folder_name

    @pytest.fixture(scope="class")
    async def dataset(
        self,
        db: InfrahubDatabase,
        initialize_registry: None,
        git_repos_source_dir_module_scope: Path,
        client: InfrahubClient,
        bus_simulator: BusSimulator,
        car_dealership_copy: tuple[Path, str],
    ) -> dict[str, str]:
        """John on the default branch and Paul on the branch are the members of the target group on the branch."""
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
            data={"name": "dealership-check-mutation", "location": f"{git_repos_source_dir_module_scope}/{repo_name}"},
        )
        await repository.save()

        await client.branch.create(branch_name=BRANCH, sync_with_git=True)
        paul = await client.create(kind=TestKind.PERSON, branch=BRANCH, data={"name": "Paul", "height": 182, "age": 40})
        await paul.save()
        branch_people = await client.get(kind=InfrahubKind.STANDARDGROUP, id=people.id, branch=BRANCH)
        await branch_people.members.fetch()
        branch_people.members.add(paul.id)
        await branch_people.save()
        definition = await client.get(kind=CoreCheckDefinition, name__value=TARGETED_DEFINITION, branch=BRANCH)
        return {"repository": repository.id, "john": john.id, "paul": paul.id, "definition": definition.id}

    @pytest.fixture(scope="class")
    async def proposed_change(
        self, db: InfrahubDatabase, client: InfrahubClient, dataset: dict[str, str]
    ) -> dict[str, str]:
        """An open proposed change on the branch, with a validator and a failed result for John."""
        proposed_change = await Node.init(schema=InfrahubKind.PROPOSEDCHANGE, db=db)
        await proposed_change.new(db=db, name="check-mutation", source_branch=BRANCH, destination_branch="main")
        await proposed_change.save(db=db)
        validator = await client.create(
            kind=CoreUserValidator,
            data={
                "label": f"Check: {TARGETED_DEFINITION}",
                "proposed_change": proposed_change.id,
                "check_definition": dataset["definition"],
                "repository": dataset["repository"],
                "conclusion": ValidatorConclusion.FAILURE.value,
            },
        )
        await validator.save()
        result = await client.create(
            kind=CoreStandardCheck,
            data={
                "name": "John",
                "origin": dataset["repository"],
                "kind": "CheckDefinition",
                "validator": validator.id,
                "created_at": "2026-01-01T00:00:00Z",
                "message": "previous run",
                "conclusion": ValidatorConclusion.FAILURE.value,
                "severity": "critical",
            },
        )
        await result.save()
        return {"validator": validator.id, "result": result.id}

    @staticmethod
    async def read_validators(client: InfrahubClient, validator_id: str) -> list[tuple[str, str | None]]:
        validators = await client.filters(kind=CoreUserValidator, ids=[validator_id])
        return [(validator.id, validator.conclusion.value) for validator in validators]

    @staticmethod
    async def read_results(
        client: InfrahubClient, validator_id: str
    ) -> list[tuple[str, str | None, str | None, str | None]]:
        results = await client.filters(kind=CoreStandardCheck, validator__ids=[validator_id])
        return [
            (result.id, result.message.value, result.conclusion.value, result.created_at.value) for result in results
        ]

    async def test_run_waits_for_every_member(
        self, client: InfrahubClient, dataset: dict[str, str], proposed_change: dict[str, str]
    ) -> None:
        validators_before = await self.read_validators(client=client, validator_id=proposed_change["validator"])
        results_before = await self.read_results(client=client, validator_id=proposed_change["validator"])
        mutation = Mutation(
            mutation="CoreCheckDefinitionRun",
            input_data={"data": {"id": TARGETED_DEFINITION}, "wait_until_completion": True},
            query={"ok": None, "task": {"id": None}},
        )

        response = await client.execute_graphql(query=mutation.render(), branch_name=BRANCH)

        assert response == {"CoreCheckDefinitionRun": {"ok": True, "task": None}}
        instances = await client.filters(
            kind=CoreCheckInstance, definition__ids=[dataset["definition"]], branch=BRANCH, populate_store=False
        )
        assert sorted(
            (instance.object.id, instance.conclusion.value, instance.message.value) for instance in instances
        ) == sorted(
            [
                (dataset["john"], ValidatorConclusion.SUCCESS.value, passed_message(owner="John", number_of_cars=1)),
                (dataset["paul"], ValidatorConclusion.SUCCESS.value, passed_message(owner="Paul", number_of_cars=0)),
            ]
        )
        assert validators_before == [(proposed_change["validator"], ValidatorConclusion.FAILURE.value)]
        assert await self.read_validators(client=client, validator_id=proposed_change["validator"]) == validators_before
        assert results_before == [
            (proposed_change["result"], "previous run", ValidatorConclusion.FAILURE.value, "2026-01-01T00:00:00Z")
        ]
        assert await self.read_results(client=client, validator_id=proposed_change["validator"]) == results_before

    async def test_run_without_waiting_returns_a_task(self, client: InfrahubClient, dataset: dict[str, str]) -> None:
        mutation = Mutation(
            mutation="CoreCheckDefinitionRun",
            input_data={
                "data": {"id": dataset["definition"], "nodes": [dataset["paul"]]},
                "wait_until_completion": False,
            },
            query={"ok": None, "task": {"id": None}},
        )

        response = await client.execute_graphql(query=mutation.render(), branch_name=BRANCH)

        assert response["CoreCheckDefinitionRun"]["ok"] is True
        assert response["CoreCheckDefinitionRun"]["task"]["id"]
