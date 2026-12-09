from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest
from infrahub_sdk.exceptions import GraphQLError

from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.merge.write_blocker import MergeWriteBlocker
from infrahub.core.registry import registry
from infrahub.core.schema import AttributeSchema, SchemaRoot
from infrahub.core.schema_change.enums import SchemaChangeApplicationStatus, SchemaChangeStepStatus
from infrahub.core.schema_change.factory import build_merge_application_repository
from infrahub.database.validation import verify_graph
from infrahub.workers.dependencies import build_database
from tests.helpers.db_query_failer import DatabaseErrorQueryInfrahubDatabase
from tests.helpers.dependency_override import override_dependency
from tests.helpers.schema.tag import TAG
from tests.helpers.schema_load import store_default_branch_schema
from tests.helpers.test_app import TestInfrahubApp

if TYPE_CHECKING:
    from fast_depends import Provider
    from infrahub_sdk import InfrahubClient

    from infrahub.database import InfrahubDatabase
    from infrahub.services import InfrahubServices

SCHEMA_FILE_VERSION = "1.0"
TAG_KIND = "TestingTag"
BRANCH_NAME = "tag-color"
TAG_VALUE = "tag-created-after-the-branch"
ATTRIBUTE_ADD_MIGRATION_QUERY = "migration_node_attribute_add_01"
DATABASE_MESSAGE = f"Neo.DatabaseError.Statement.ExecutionFailed: could not write the value '{TAG_VALUE}'"
SCHEMA_VERTEX_KINDS = ["SchemaNode", "SchemaGeneric", "SchemaAttribute", "SchemaRelationship"]


def _schema_file(schema_root: SchemaRoot) -> dict[str, Any]:
    schema_root.version = SCHEMA_FILE_VERSION
    return schema_root.model_dump(exclude_unset=True)


@dataclass(frozen=True)
class BranchWithANewAttribute:
    """A branch that added the color of a tag, and a tag that the default branch created after the branch."""

    branch_name: str
    tag_id: str


class TestMergeStepFailure(TestInfrahubApp):
    """What the `BranchMerge` mutation returns when a step of the merge fails after the first write of the merge."""

    @pytest.fixture(scope="class")
    async def branch_with_a_new_attribute(
        self, db: InfrahubDatabase, initialize_registry: None, client: InfrahubClient
    ) -> BranchWithANewAttribute:
        await store_default_branch_schema(db=db)
        response = await client.schema.load(schemas=[_schema_file(SchemaRoot(nodes=[TAG.duplicate()]))])
        assert response.errors == {}
        branch = await client.branch.create(branch_name=BRANCH_NAME)
        tag = await client.create(kind=TAG_KIND, name=TAG_VALUE)
        await tag.save()

        tag_with_color = TAG.duplicate()
        tag_with_color.id = registry.schema.get_node_schema(name=TAG_KIND, branch=branch.name, duplicate=False).id
        tag_with_color.attributes.append(AttributeSchema(name="color", kind="Text", optional=True))
        response = await client.schema.load(
            schemas=[_schema_file(SchemaRoot(nodes=[tag_with_color]))], branch=branch.name
        )
        assert response.errors == {}
        return BranchWithANewAttribute(branch_name=branch.name, tag_id=tag.id)

    async def test_migration_that_fails_with_a_database_error_gives_a_text_that_names_the_migration_and_its_schema_path(
        self,
        db: InfrahubDatabase,
        db_class: InfrahubDatabase,
        client: InfrahubClient,
        service: InfrahubServices,
        dependency_provider: Provider,
        branch_with_a_new_attribute: BranchWithANewAttribute,
    ) -> None:
        failing_database = DatabaseErrorQueryInfrahubDatabase.with_message(
            db=db_class, failing_query_names={ATTRIBUTE_ADD_MIGRATION_QUERY}, error_message=DATABASE_MESSAGE
        )

        with (
            override_dependency(
                build_database,
                lambda singleton=True: failing_database,  # noqa: ARG005
                dependency_provider=dependency_provider,
            ),
            pytest.raises(GraphQLError) as failure,
        ):
            await client.branch.merge(branch_name=branch_with_a_new_attribute.branch_name)

        messages = [error["message"] for error in failure.value.errors]
        assert messages == [
            "Failed to merge branch 'tag-color': the schema change 'testingtag_color_add' (version 2) failed in "
            "the migration node.attribute.add on schema/TestingTag/color. The merge was rolled back and the default "
            "branch is unchanged. Fix the cause and merge again."
        ]
        assert "Neo." not in messages[0]
        assert TAG_VALUE not in messages[0]

        async with db.start_session() as session:
            saved_branch = await Branch.get_by_name(db=session, name=branch_with_a_new_attribute.branch_name)
            application = await build_merge_application_repository(db=session).get_latest_merge_application(
                source_branch=branch_with_a_new_attribute.branch_name
            )
        assert saved_branch.status == BranchStatus.OPEN
        assert application is not None
        assert application.application.status is SchemaChangeApplicationStatus.ROLLED_BACK
        assert application.application.error == messages[0]
        assert [step.status for step in application.steps] == [SchemaChangeStepStatus.FAILED]
        assert await MergeWriteBlocker(cache=service.cache).get() is None
        tag_schema = registry.schema.get_node_schema(name=TAG_KIND, branch=registry.default_branch, duplicate=False)
        assert sorted(attribute.name for attribute in tag_schema.attributes) == ["description", "name"]
        await verify_graph(db=db, kinds=[TAG_KIND, *SCHEMA_VERTEX_KINDS])
