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
BRANCH_WITH_TAGS = "tags-created"
SCHEMA_INTEGRITY_LABEL = "Schema Integrity"


@dataclass(frozen=True)
class SchemaCheck:
    label: str | None
    conclusion: str
    message: str | None
    conflicts: dict[str, Any] | list[Any]


@dataclass(frozen=True)
class SchemaCheckResult:
    state: str
    conclusion: str
    checks: list[SchemaCheck]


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
                    state=validator.state.value.value,
                    conclusion=validator.conclusion.value.value,
                    checks=[
                        SchemaCheck(
                            label=check.label.value,
                            conclusion=check.conclusion.value.value,
                            message=check.message.value,
                            conflicts=check.conflicts.value,
                        )
                        for check in checks.values()
                    ],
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

        assert result == SchemaCheckResult(
            state="completed",
            conclusion="success",
            checks=[SchemaCheck(label="Data Conflict", conclusion="success", message=None, conflicts=[])],
        )


class TestSchemaIntegrityWithAnAttributeThatTheDefaultBranchAddsWithADefaultValue(TestInfrahubApp):
    """A branch creates two tags, then the default branch adds an attribute with a default value to the tag."""

    @pytest.fixture(scope="class")
    async def branch_with_tags_that_lack_the_attribute_of_the_default_branch(
        self, initialize_registry: None, client: InfrahubClient
    ) -> str:
        response = await client.schema.load(schemas=[_schema_file(schema_root=SchemaRoot(nodes=[TAG.duplicate()]))])
        assert response.errors == {}
        tag = await client.create(kind=TAG_KIND, name="tag-of-the-default-branch")
        await tag.save()
        branch = await client.branch.create(branch_name=BRANCH_WITH_TAGS)
        for name in ("first-tag-of-the-branch", "second-tag-of-the-branch"):
            tag = await client.create(kind=TAG_KIND, name=name, branch=branch.name)
            await tag.save()

        tag_schema = TAG.duplicate()
        tag_schema.id = registry.schema.get_node_schema(
            name=TAG_KIND, branch=registry.default_branch, duplicate=False
        ).id
        tag_schema.attributes.append(
            AttributeSchema(name="asset_tag", kind="Text", optional=True, default_value="unassigned")
        )
        response = await client.schema.load(schemas=[_schema_file(schema_root=SchemaRoot(nodes=[tag_schema]))])
        assert response.errors == {}
        return branch.name

    async def test_schema_check_passes_for_a_branch_whose_nodes_lack_the_attribute_that_the_default_branch_added(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        branch_with_tags_that_lack_the_attribute_of_the_default_branch: str,
    ) -> None:
        proposed_change = await client.create(
            kind=SdkCoreProposedChange,
            data={
                "source_branch": branch_with_tags_that_lack_the_attribute_of_the_default_branch,
                "destination_branch": registry.default_branch,
                "name": "create-two-tags",
            },
        )
        await proposed_change.save()

        result = await _wait_for_the_schema_check(db=db, proposed_change_id=proposed_change.id)

        assert result == SchemaCheckResult(
            state="completed",
            conclusion="success",
            checks=[SchemaCheck(label="Data Conflict", conclusion="success", message=None, conflicts=[])],
        )
