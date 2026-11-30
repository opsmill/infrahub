"""The schema integrity check of a proposed change reads the value that the source branch cleared in its schema."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from uuid import uuid4

import pytest
from tests.helpers.test_app import TestInfrahubApp

from infrahub.core import registry
from infrahub.core.constants import InfrahubKind
from infrahub.core.diff.coordinator import DiffCoordinator
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.dependencies.registry import get_component_registry
from infrahub.message_bus.types import ProposedChangeBranchDiff
from infrahub.proposed_change.branch_diff import set_diff_summary_cache
from infrahub.proposed_change.models import RequestProposedChangeSchemaIntegrity
from infrahub.proposed_change.tasks import run_proposed_change_schema_integrity_check

if TYPE_CHECKING:
    from infrahub_sdk import InfrahubClient
    from tests.adapters.cache import MemoryCache

    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase

WIDGET_KIND = "TestingWidget"
WIDGET_PROFILE_KIND = "ProfileTestingWidget"
STORED_REGEX = "^[a-z]+$"
REJECTED_BY_STORED_REGEX = "ABC"


def _widget_file(code_attribute: dict[str, Any]) -> dict[str, Any]:
    return {
        "version": "1.0",
        "nodes": [
            {
                "name": "Widget",
                "namespace": "Testing",
                "generate_profile": True,
                "attributes": [
                    {"name": "name", "kind": "Text", "unique": True},
                    {"name": "code", "kind": "Text", "optional": True, **code_attribute},
                ],
            }
        ],
    }


STORED_FILE = _widget_file({"parameters": {"regex": STORED_REGEX}})
CLEARING_FILE = _widget_file({"parameters": {"regex": None}})
RELABELING_FILE = _widget_file({"label": "Product code", "parameters": {"regex": STORED_REGEX}})


class TestSchemaIntegrityOfAClearedRegex(TestInfrahubApp):
    @pytest.fixture(scope="class")
    async def widget_schema(self, initialize_registry: None, client: InfrahubClient) -> None:
        await client.schema.load(schemas=[STORED_FILE])

    async def _branch_with_cleared_regex(self, client: InfrahubClient, name: str) -> Branch:
        await client.branch.create(branch_name=name)
        await client.schema.load(schemas=[CLEARING_FILE], branch=name)
        branch = registry.get_branch_from_registry(branch=name)
        code = registry.schema.get_schema_branch(name=name).get(name=WIDGET_KIND).get_attribute("code")
        assert code.parameters.regex is None
        return branch

    async def _check_conclusions(
        self, db: InfrahubDatabase, client: InfrahubClient, cache: MemoryCache, branch: Branch
    ) -> list[str]:
        diff_coordinator = await get_component_registry().get_component(DiffCoordinator, db=db, branch=branch)
        await diff_coordinator.update_branch_diff(
            base_branch=registry.get_branch_from_registry(branch=registry.default_branch), diff_branch=branch
        )
        proposed_change = await Node.init(db=db, schema=InfrahubKind.PROPOSEDCHANGE)
        await proposed_change.new(
            db=db, name=f"pc-{branch.name}", source_branch=branch.name, destination_branch=registry.default_branch
        )
        await proposed_change.save(db=db)
        model = RequestProposedChangeSchemaIntegrity(
            proposed_change=proposed_change.id,
            source_branch=branch.name,
            source_branch_sync_with_git=False,
            destination_branch=registry.default_branch,
            branch_diff=ProposedChangeBranchDiff(pipeline_id=uuid4(), repositories=[]),
        )
        await set_diff_summary_cache(
            pipeline_id=model.branch_diff.pipeline_id,
            diff_summary=await client.get_diff_summary(branch=branch.name),
            cache=cache,
        )

        await run_proposed_change_schema_integrity_check(model=model)

        validators = await NodeManager.query(
            db=db, schema=InfrahubKind.SCHEMAVALIDATOR, filters={"proposed_change__ids": [proposed_change.id]}
        )
        conclusions: list[str] = []
        for validator in validators:
            checks = await validator.checks.get_peers(db=db)
            conclusions.extend(check.conclusion.value.value for check in checks.values())
        return conclusions

    @pytest.mark.usefixtures("widget_schema")
    async def test_check_accepts_a_branch_node_that_the_cleared_regex_rejected(
        self, db: InfrahubDatabase, client: InfrahubClient, memory_cache: MemoryCache
    ) -> None:
        branch = await self._branch_with_cleared_regex(client=client, name="clear-node")
        widget = await client.create(kind=WIDGET_KIND, branch=branch.name, name="widget", code=REJECTED_BY_STORED_REGEX)
        await widget.save()

        conclusions = await self._check_conclusions(db=db, client=client, cache=memory_cache, branch=branch)

        assert conclusions == ["success"]

    @pytest.mark.usefixtures("widget_schema")
    async def test_check_accepts_a_branch_profile_that_the_cleared_regex_rejected(
        self, db: InfrahubDatabase, client: InfrahubClient, memory_cache: MemoryCache
    ) -> None:
        branch = await self._branch_with_cleared_regex(client=client, name="clear-profile")
        profile = await client.create(
            kind=WIDGET_PROFILE_KIND, branch=branch.name, profile_name="profile", code=REJECTED_BY_STORED_REGEX
        )
        await profile.save()

        conclusions = await self._check_conclusions(db=db, client=client, cache=memory_cache, branch=branch)

        assert conclusions == ["success"]

    @pytest.mark.usefixtures("widget_schema")
    async def test_check_ignores_an_unrelated_change_on_main(
        self, db: InfrahubDatabase, client: InfrahubClient, memory_cache: MemoryCache
    ) -> None:
        branch = await self._branch_with_cleared_regex(client=client, name="clear-unrelated")
        widget = await client.create(kind=WIDGET_KIND, branch=branch.name, name="widget", code=REJECTED_BY_STORED_REGEX)
        await widget.save()
        await client.schema.load(schemas=[RELABELING_FILE])

        conclusions = await self._check_conclusions(db=db, client=client, cache=memory_cache, branch=branch)

        main_code = registry.schema.get_schema_branch(name=registry.default_branch).get(name=WIDGET_KIND)
        assert main_code.get_attribute("code").label == "Product code"
        assert conclusions == ["success"]

    @pytest.mark.usefixtures("widget_schema")
    async def test_check_rejects_a_branch_node_that_the_regex_set_on_main_rejects(
        self, db: InfrahubDatabase, client: InfrahubClient, memory_cache: MemoryCache
    ) -> None:
        await client.schema.load(schemas=[CLEARING_FILE])
        await client.branch.create(branch_name="keep-regex")
        branch = registry.get_branch_from_registry(branch="keep-regex")
        widget = await client.create(kind=WIDGET_KIND, branch=branch.name, name="widget", code=REJECTED_BY_STORED_REGEX)
        await widget.save()
        await client.schema.load(schemas=[STORED_FILE])

        conclusions = await self._check_conclusions(db=db, client=client, cache=memory_cache, branch=branch)

        branch_code = registry.schema.get_schema_branch(name=branch.name).get(name=WIDGET_KIND).get_attribute("code")
        main_code = registry.schema.get_schema_branch(name=registry.default_branch).get(name=WIDGET_KIND)
        assert (branch_code.parameters.regex, main_code.get_attribute("code").parameters.regex) == (None, STORED_REGEX)
        assert conclusions == ["failure", "failure", "failure"]
