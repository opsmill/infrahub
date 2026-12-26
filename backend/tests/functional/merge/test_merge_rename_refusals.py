from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest
from infrahub_sdk.exceptions import GraphQLError

from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.manager import NodeManager
from infrahub.core.merge.write_blocker import MergeWriteBlocker
from infrahub.core.registry import registry
from infrahub.core.schema import SchemaRoot
from infrahub.core.schema_change.enums import SchemaChangeApplicationStatus, SchemaChangeStepStatus
from infrahub.core.schema_change.factory import build_merge_application_repository
from infrahub.database.validation import verify_graph
from tests.helpers.schema.tag import TAG
from tests.helpers.schema_load import build_schema_file
from tests.helpers.test_app import TestInfrahubApp

if TYPE_CHECKING:
    from infrahub_sdk import InfrahubClient

    from infrahub.core.schema import NodeSchema
    from infrahub.database import InfrahubDatabase
    from infrahub.services import InfrahubServices

TAG_KIND = "TestingTag"
TAG_DESCRIPTION = "blue"


@dataclass(frozen=True)
class DefaultBranchDataset:
    """The node that the default branch holds before the scenario: one tag."""

    tag_id: str


async def _rename_attribute(
    client: InfrahubClient, *, branch_name: str, definition: NodeSchema, name: str, new_name: str
) -> None:
    """Load a schema file on a branch that gives an attribute of a kind another name.

    Args:
        definition: The kind as the schema of the branch holds it, which the call changes.

    """
    attribute = definition.get_attribute(name=name)
    stored = registry.schema.get_node_schema(name=definition.kind, branch=branch_name, duplicate=False)
    attribute.id = stored.get_attribute(name=name).id
    attribute.name = new_name
    response = await client.schema.load(schemas=[build_schema_file(SchemaRoot(nodes=[definition]))], branch=branch_name)
    assert response.errors == {}


async def _assert_merge_is_stored_as_refused(
    db: InfrahubDatabase, service: InfrahubServices, *, branch_name: str, refusal: str
) -> None:
    """Check that a refused merge left its branch open, stored its refusal, did not reach its one step and holds no write block."""
    async with db.start_session() as session:
        saved_branch = await Branch.get_by_name(db=session, name=branch_name)
        application = await build_merge_application_repository(db=session).get_latest_merge_application(
            branch=branch_name
        )
    assert saved_branch.status == BranchStatus.OPEN
    assert application is not None
    assert application.application.status is SchemaChangeApplicationStatus.REFUSED
    assert application.application.error == refusal
    assert [step.status for step in application.steps] == [SchemaChangeStepStatus.NOT_REACHED]
    assert await MergeWriteBlocker(cache=service.cache).get() is None


class TestMergeRefusals(TestInfrahubApp):
    """What refuses the merge of a branch through the `BranchMerge` mutation.

    The schema of the default branch is loaded as a schema file, so it is stored as a schema change.
    """

    @pytest.fixture(scope="class")
    async def default_branch_dataset(self, initialize_registry: None, client: InfrahubClient) -> DefaultBranchDataset:
        response = await client.schema.load(schemas=[build_schema_file(SchemaRoot(nodes=[TAG.duplicate()]))])
        assert response.errors == {}

        tag = await client.create(kind=TAG_KIND, name="tag-1", description=TAG_DESCRIPTION)
        await tag.save()

        return DefaultBranchDataset(tag_id=tag.id)

    async def test_value_changed_on_the_branch_for_an_attribute_that_the_default_branch_renamed_refuses_the_merge(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        service: InfrahubServices,
        default_branch_dataset: DefaultBranchDataset,
    ) -> None:
        branch = await client.branch.create(branch_name="tag-description-value")
        tag_id = default_branch_dataset.tag_id
        tag_on_branch = await client.get(kind=TAG_KIND, id=tag_id, branch=branch.name)
        tag_on_branch.description.value = "green"
        await tag_on_branch.save()
        await _rename_attribute(
            client,
            branch_name=registry.default_branch,
            definition=TAG.duplicate(),
            name="description",
            new_name="summary",
        )

        expected = (
            "The default branch renamed the attribute 'description' of 'TestingTag' to 'summary', and the branch "
            f"changed its value on 1 node ({tag_id}). Set the value of 'description' on the branch back to its value when "
            "the branch was created or last rebased, rebase the branch, then set the value again under the name "
            "'summary'."
        )
        # The text of the SDK error also holds the query and every field of each error, so only the refusal is matched.
        with pytest.raises(GraphQLError, match=re.escape(expected)) as refusal:
            await client.branch.merge(branch_name=branch.name)

        assert [error["message"] for error in refusal.value.errors] == [expected]
        tag_after = await NodeManager.get_one(db=db, id=tag_id, branch=registry.default_branch)
        assert tag_after is not None
        assert tag_after.get_attribute("summary").value == TAG_DESCRIPTION
        await _assert_merge_is_stored_as_refused(db, service, branch_name=branch.name, refusal=expected)
        await verify_graph(db=db, kinds=[TAG_KIND])
