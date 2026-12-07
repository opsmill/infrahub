from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest
from infrahub_sdk.protocols import CoreProposedChange as SdkCoreProposedChange
from tests.helpers.constants import PREFECT_EVENT_WAIT_SECONDS
from tests.helpers.schema.tag import TAG
from tests.helpers.test_app import TestInfrahubApp

from infrahub.core.manager import NodeManager
from infrahub.core.protocols import CoreProposedChange, CoreSchemaCheck
from infrahub.core.registry import registry
from infrahub.core.schema import AttributeSchema, SchemaRoot

if TYPE_CHECKING:
    from infrahub_sdk import InfrahubClient

    from infrahub.database import InfrahubDatabase

SCHEMA_FILE_VERSION = "1.0"
TAG_KIND = "TestingTag"
BRANCH_NAME = "tag-asset-tag"
SCHEMA_INTEGRITY_LABEL = "Schema Integrity"


@dataclass(frozen=True)
class SchemaCheckResult:
    conclusion: str
    checks: list[tuple[str, dict[str, Any] | list[Any]]]
    """The conclusion and the conflicts of each check of the validator."""


def _tag_file_with_an_asset_tag(branch_name: str) -> dict[str, Any]:
    """Return the schema file of the tag of a branch, with one more attribute."""
    tag = TAG.duplicate()
    tag.id = registry.schema.get_node_schema(name=TAG_KIND, branch=branch_name, duplicate=False).id
    tag.attributes.append(AttributeSchema(name="asset_tag", kind="Text", optional=True))
    return _schema_file(schema_root=SchemaRoot(nodes=[tag]))


def _schema_file(schema_root: SchemaRoot) -> dict[str, Any]:
    schema_root.version = SCHEMA_FILE_VERSION
    return schema_root.model_dump(exclude_unset=True)


async def _wait_for_the_schema_check(db: InfrahubDatabase, proposed_change_id: str) -> SchemaCheckResult:
    """Return what the Schema Integrity validator of a proposed change holds once it completed.

    Raises:
        AssertionError: When the validator does not complete within the wait window.

    """
    for _ in range(PREFECT_EVENT_WAIT_SECONDS):
        proposed_change = await NodeManager.get_one(
            db=db, id=proposed_change_id, kind=CoreProposedChange, raise_on_error=True
        )
        for validator in (await proposed_change.validations.get_peers(db=db)).values():
            if validator.label.value == SCHEMA_INTEGRITY_LABEL and validator.state.value.value == "completed":
                checks = await validator.checks.get_peers(db=db, peer_type=CoreSchemaCheck)
                return SchemaCheckResult(
                    conclusion=validator.conclusion.value.value,
                    checks=[(check.conclusion.value.value, check.conflicts.value) for check in checks.values()],
                )
        await asyncio.sleep(1)
    raise AssertionError(f"The Schema Integrity validator of the proposed change {proposed_change_id} did not complete")


class TestSchemaIntegrityWithTheSameAttributeAddedOnBothBranches(TestInfrahubApp):
    """Both branches add the same attribute to a tag, and the branch creates a tag.

    The tag gives the check a constraint to validate: a check with no constraint records no result.
    """

    @pytest.fixture(scope="class")
    async def branch_with_the_attribute_of_the_default_branch(
        self, initialize_registry: None, client: InfrahubClient
    ) -> str:
        response = await client.schema.load(schemas=[_schema_file(schema_root=SchemaRoot(nodes=[TAG.duplicate()]))])
        assert response.errors == {}
        branch = await client.branch.create(branch_name=BRANCH_NAME)

        response = await client.schema.load(
            schemas=[_tag_file_with_an_asset_tag(branch_name=branch.name)], branch=branch.name
        )
        assert response.errors == {}
        response = await client.schema.load(schemas=[_tag_file_with_an_asset_tag(branch_name=registry.default_branch)])
        assert response.errors == {}
        tag = await client.create(kind=TAG_KIND, name="tag-of-the-branch", branch=branch.name)
        await tag.save()
        return branch.name

    async def test_schema_check_passes_with_no_conflict_on_the_attribute_that_both_branches_added(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        branch_with_the_attribute_of_the_default_branch: str,
    ) -> None:
        proposed_change = await client.create(
            kind=SdkCoreProposedChange,
            data={
                "source_branch": branch_with_the_attribute_of_the_default_branch,
                "destination_branch": registry.default_branch,
                "name": "add-the-asset-tag",
            },
        )
        await proposed_change.save()

        result = await _wait_for_the_schema_check(db=db, proposed_change_id=proposed_change.id)

        assert result == SchemaCheckResult(conclusion="success", checks=[("success", [])])
