from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from infrahub.core.constants import InfrahubKind, ValidatorConclusion
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.schema_change.enums import SchemaChangeValidationResult
from tests.constants import TestKind
from tests.helpers.file_repo import FileRepo
from tests.helpers.schema import CAR_SCHEMA, load_schema
from tests.helpers.test_app import TestInfrahubApp

from .helpers import read_data_validations

if TYPE_CHECKING:
    from pathlib import Path

    from infrahub_sdk import InfrahubClient

    from infrahub.database import InfrahubDatabase
    from tests.adapters.message_bus import BusSimulator


@pytest.mark.usefixtures("pinned_merge_failure_grace_period")
class TestProposedChangePipelineRepository(TestInfrahubApp):
    @pytest.fixture(scope="class")
    async def initial_dataset(
        self,
        db: InfrahubDatabase,
        initialize_registry: None,
        git_repos_source_dir_module_scope: Path,
        client: InfrahubClient,
        bus_simulator: BusSimulator,
        prefect_test_fixture: None,
    ) -> None:
        await load_schema(db, schema=CAR_SCHEMA)

        john = await Node.init(schema=TestKind.PERSON, db=db)
        await john.new(db=db, name="John", height=175, age=25, description="The famous Joe Doe")
        await john.save(db=db)
        koenigsegg = await Node.init(schema=TestKind.MANUFACTURER, db=db)
        await koenigsegg.new(db=db, name="Koenigsegg")
        await koenigsegg.save(db=db)
        people = await Node.init(schema=InfrahubKind.STANDARDGROUP, db=db)
        await people.new(db=db, name="people", members=[john])
        await people.save(db=db)

        jesko = await Node.init(schema=TestKind.CAR, db=db)
        await jesko.new(
            db=db,
            name="Jesko",
            color="Red",
            description="A limited production mid-engine sports car",
            owner=john,
            manufacturer=koenigsegg,
        )
        await jesko.save(db=db)

        branch1 = await client.branch.create(branch_name="branch1")

        FileRepo(name="car-dealership", sources_directory=git_repos_source_dir_module_scope)
        client_repository = await client.create(
            kind=InfrahubKind.REPOSITORY,
            data={"name": "car-dealership", "location": f"{git_repos_source_dir_module_scope}/car-dealership"},
            branch=branch1.name,
        )
        await client_repository.save()

        richard = await Node.init(schema=TestKind.PERSON, db=db, branch=branch1.name)
        await richard.new(db=db, name="Richard", height=180, description="The less famous Richard Doe")
        await richard.save(db=db)

        # Generators are dispatched per field the query reads; touch one of John's so he is
        # reselected on this branch rather than skipped as unchanged.
        john_on_branch = await NodeManager.get_one(db=db, id=john.id, branch=branch1.name, raise_on_error=True)
        john_on_branch.description.value = "The famous Joe Doe, updated on branch1"
        await john_on_branch.save(db=db)

    async def test_create_proposed_change(
        self,
        db: InfrahubDatabase,
        initial_dataset: None,
        client: InfrahubClient,
    ) -> None:
        """Run the full pipeline for a proposed change against a branch that links a repository.

        Every definition in the repository's ``.infrahub.yml`` yields exactly one validator,
        all of them succeed, and the generators emit their tags.
        """
        proposed_change_create = await client.create(
            kind=InfrahubKind.PROPOSEDCHANGE,
            data={"source_branch": "branch1", "destination_branch": "main", "name": "add repository"},
        )
        await proposed_change_create.save()

        proposed_change = await NodeManager.get_one(
            db=db, id=proposed_change_create.id, kind=InfrahubKind.PROPOSEDCHANGE, raise_on_error=True
        )
        peers = await proposed_change.validations.get_peers(db=db)
        assert peers

        validators_per_label = {peer.label.value: peer for peer in peers.values()}

        expected_validators = [
            "Data Integrity",
            "Repository Validator: car-dealership",
            "Check: car_description_check",
            "Check: owner_age_check",
            "Generator Validator: cartags",
            "Generator Validator: cartags_convert_response",
            "Generator Validator: cartags_title",
            "Artifact Validator: Ownership report",
            "Artifact Validator: Ownership report Yaml",
            "Artifact Validator: name report",
            "Artifact Validator: car spec markdown",
            "Artifact Validator: converted-owner",
        ]
        assert len(peers) == len(expected_validators)
        assert set(expected_validators) == set(validators_per_label.keys())

        for validator in validators_per_label.values():
            assert validator.conclusion.value.value == ValidatorConclusion.SUCCESS.value

        validations = await read_data_validations(db=db, branch="branch1")
        assert {validation.result for validation in validations} == {SchemaChangeValidationResult.PASSED}

        tags = await client.all(kind=TestKind.TAG, branch="branch1")
        assert "john-jesko" in [tag.name.value for tag in tags]
        assert "InfrahubNode-john-jesko" in [tag.name.value for tag in tags]
