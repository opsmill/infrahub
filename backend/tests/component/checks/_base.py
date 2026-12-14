"""Shared fixtures and helpers for the tests of the check instance store."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

import pytest

from infrahub import lock
from infrahub.checks.instances import CheckInstanceDefinition, CheckInstanceStore
from infrahub.checks.members import GroupMember
from infrahub.core.constants import InfrahubKind
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.protocols import CoreCheckInstance
from infrahub.core.schema import SchemaRoot
from infrahub.server import app
from tests.adapters.workflow import WorkflowRecorder
from tests.helpers.schema import TAG, load_schema
from tests.helpers.test_app import TestInfrahubAppWithoutLocalWorkflow
from tests.helpers.workflow_override import override_workflow

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from fast_depends import Provider
    from infrahub_sdk import InfrahubClient

    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase
    from infrahub.services import InfrahubServices
    from infrahub.services.adapters.workflow.local import WorkflowLocalExecution

LOG = logging.getLogger(__name__)
TAG_NAMES = ("red", "green", "blue")


async def read_instances(db: InfrahubDatabase, branch: Branch, definition_id: str) -> dict[str, tuple[str, str | None]]:
    """Return the name and the member of each check instance of the definition on the branch, by instance ID."""
    nodes = await NodeManager.query(
        db=db, schema=CoreCheckInstance, branch=branch, filters={"definition__ids": [definition_id]}
    )
    return {node.id: (node.name.value, await node.object.get_peer_id(db=db)) for node in nodes}


def build_store(client: InfrahubClient, branch: Branch) -> CheckInstanceStore:
    return CheckInstanceStore(client=client, branch=branch.name, lock_registry=lock.registry, log=LOG)


class CheckInstanceStoreTestBase(TestInfrahubAppWithoutLocalWorkflow):
    @pytest.fixture(scope="class", autouse=True)
    async def workflow_recorder(
        self, service: InfrahubServices, dependency_provider: Provider
    ) -> AsyncGenerator[WorkflowRecorder]:
        with override_workflow(WorkflowRecorder(), dependency_provider=dependency_provider) as recorder:
            yield recorder

    @pytest.fixture(scope="class", autouse=True)
    async def service(self, workflow_local: WorkflowLocalExecution, test_client: Any) -> InfrahubServices:
        return app.state.service

    @pytest.fixture(scope="class")
    async def dataset(self, db: InfrahubDatabase, default_branch: Branch, client: InfrahubClient) -> dict[str, Any]:
        """Three tags and a repository that holds the check definitions."""
        await load_schema(db=db, schema=SchemaRoot(nodes=[TAG]), update_db=True)
        tags: dict[str, Node] = {}
        for name in TAG_NAMES:
            tag = await Node.init(db=db, schema="TestingTag")
            await tag.new(db=db, name=name)
            await tag.save(db=db)
            tags[name] = tag

        repository = await Node.init(db=db, schema=InfrahubKind.READONLYREPOSITORY)
        await repository.new(db=db, name="checks", ref=default_branch.name, commit="commit01", location="location01")
        await repository.save(db=db)
        return {"tags": tags, "repository": repository}

    @staticmethod
    async def create_definition(
        db: InfrahubDatabase, dataset: dict[str, Any], name: str, members: list[str] | None
    ) -> CheckInstanceDefinition:
        """Create a check definition on the default branch, targeted at a group of the named tags, or global when members is None."""
        group: Node | None = None
        if members is not None:
            group = await Node.init(db=db, schema=InfrahubKind.STANDARDGROUP)
            await group.new(db=db, name=f"{name}-targets", members=[dataset["tags"][member] for member in members])
            await group.save(db=db)
        definition = await Node.init(db=db, schema=InfrahubKind.CHECKDEFINITION)
        await definition.new(
            db=db,
            name=name,
            file_path="checks/check.py",
            class_name="Check",
            repository=dataset["repository"],
            targets=group,
        )
        await definition.save(db=db)
        return CheckInstanceDefinition(definition_id=definition.id, definition_name=name, targeted=group is not None)

    @staticmethod
    def members(dataset: dict[str, Any], *names: str) -> list[GroupMember]:
        return [
            GroupMember(member_id=dataset["tags"][name].id, kind="TestingTag", display_label=name) for name in names
        ]
