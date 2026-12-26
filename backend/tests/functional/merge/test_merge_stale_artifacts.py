from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from infrahub_sdk.protocols import CoreArtifact, CoreArtifactDefinition, CoreStandardGroup, CoreTransformJinja2

from infrahub.core.constants import InfrahubKind
from infrahub.core.node import Node
from infrahub.core.schema import AttributeSchema, NodeSchema, SchemaRoot
from tests.helpers.file_repo import FileRepo
from tests.helpers.schema import load_schema
from tests.helpers.test_app import TestInfrahubApp

if TYPE_CHECKING:
    from pathlib import Path

    from infrahub_sdk import InfrahubClient

    from infrahub.database import InfrahubDatabase
    from tests.adapters.message_bus import BusSimulator

DEVICE_KIND = "TestNetworkDevice"
DEVICE_NAMES = ("dev1", "dev2", "dev3", "dev4", "dev5")

DEVICE_SCHEMA = SchemaRoot(
    nodes=[
        NodeSchema(
            name="NetworkDevice",
            namespace="Test",
            default_filter="name__value",
            display_label="name__value",
            inherit_from=["CoreArtifactTarget"],
            uniqueness_constraints=[["name__value"]],
            attributes=[
                AttributeSchema(name="name", kind="Text", unique=True),
                AttributeSchema(name="color", kind="Text", optional=True),
            ],
        )
    ]
)


class TestMergeDeletesStaleArtifacts(TestInfrahubApp):
    """A merge that takes targets out of a target group deletes their artifacts on the default branch.

    Each test merges its own branch into the default branch and starts from the artifacts that the previous one left.
    """

    @pytest.fixture(scope="class")
    async def dataset(
        self,
        db: InfrahubDatabase,
        initialize_registry: None,
        git_repos_dir_module_scope: Path,
        git_repos_source_dir_module_scope: Path,
        client: InfrahubClient,
        bus_simulator: BusSimulator,
        prefect_test_fixture: None,
    ) -> dict[str, str]:
        """Give each device an artifact on the default branch, and return the device ids by name."""
        await load_schema(db=db, schema=DEVICE_SCHEMA, update_db=True)

        devices = []
        for name in DEVICE_NAMES:
            device = await Node.init(db=db, schema=DEVICE_KIND)
            await device.new(db=db, name=name)
            await device.save(db=db)
            devices.append(device)
        group = await Node.init(db=db, schema=InfrahubKind.STANDARDGROUP)
        await group.new(db=db, name="devices", members=devices)
        await group.save(db=db)

        git_repo = FileRepo(name="artifact-regen-e2e", sources_directory=git_repos_source_dir_module_scope)
        repository = await client.create(
            kind=InfrahubKind.REPOSITORY, data={"name": git_repo.name, "location": git_repo.path}
        )
        await repository.save()

        transform = await client.get(kind=CoreTransformJinja2, name__value="render-jinja")
        artifact_definition = await Node.init(db=db, schema=InfrahubKind.ARTIFACTDEFINITION)
        await artifact_definition.new(
            db=db,
            name="device-artifact",
            targets=group,
            transformation=transform.id,
            content_type="text/plain",
            artifact_name="device-config",
            parameters={"value": {"ids": "id"}},
            # Without a fingerprint, a merge regenerates every member instead of the ones it changed.
            fingerprint="fingerprint-computed",
        )
        await artifact_definition.save(db=db)
        definition = await client.get(kind=CoreArtifactDefinition, id=artifact_definition.id)
        await definition.generate()

        return {device.name.value: device.id for device in devices}

    async def _artifact_targets(self, client: InfrahubClient) -> list[str | None]:
        """Return the sorted target ids of the artifacts on the default branch, None for a target that is gone."""
        artifacts = await client.filters(kind=CoreArtifact, name__value="device-config", include=["object"])
        return sorted((artifact.object.id for artifact in artifacts), key=str)

    async def test_deleting_a_target_deletes_its_artifact(
        self, dataset: dict[str, str], client: InfrahubClient
    ) -> None:
        assert await self._artifact_targets(client=client) == sorted(dataset.values())

        branch = await client.branch.create(branch_name="delete-target", sync_with_git=False)
        device = await client.get(kind=DEVICE_KIND, id=dataset["dev1"], branch=branch.name)
        await device.delete()
        await client.branch.merge(branch_name=branch.name)

        remaining = await self._artifact_targets(client=client)
        assert remaining == sorted(dataset[name] for name in ("dev2", "dev3", "dev4", "dev5"))

    async def test_removing_a_target_from_the_group_deletes_its_artifact(
        self, dataset: dict[str, str], client: InfrahubClient
    ) -> None:
        branch = await client.branch.create(branch_name="remove-target", sync_with_git=False)
        group = await client.get(kind=CoreStandardGroup, name__value="devices", branch=branch.name, include=["members"])
        group.members.remove(dataset["dev2"])
        await group.save()
        await client.branch.merge(branch_name=branch.name)

        remaining = await self._artifact_targets(client=client)
        assert remaining == sorted(dataset[name] for name in ("dev3", "dev4", "dev5"))

    async def test_deleting_a_target_and_changing_another_deletes_only_the_artifact_of_the_deleted_one(
        self, dataset: dict[str, str], client: InfrahubClient
    ) -> None:
        branch = await client.branch.create(branch_name="delete-and-change", sync_with_git=False)
        deleted = await client.get(kind=DEVICE_KIND, id=dataset["dev3"], branch=branch.name)
        await deleted.delete()
        changed = await client.get(kind=DEVICE_KIND, id=dataset["dev4"], branch=branch.name)
        changed.name.value = "dev4-renamed"
        await changed.save()
        await client.branch.merge(branch_name=branch.name)

        remaining = await self._artifact_targets(client=client)
        assert remaining == sorted(dataset[name] for name in ("dev4", "dev5"))
