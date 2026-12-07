"""Test that merging a branch keeps one copy of a schema that is loaded on both branches."""

from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core import registry
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.database.validation import verify_graph
from tests.constants import TestKind
from tests.helpers.schema import CAR_SCHEMA
from tests.helpers.test_app import TestInfrahubApp

if TYPE_CHECKING:
    from infrahub_sdk import InfrahubClient

    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase

DUPLICATED_KINDS = [TestKind.CAR, TestKind.MANUFACTURER, TestKind.PERSON]


class TestSchemaDuplicateMerge(TestInfrahubApp):
    """Test that loading the same schema on both main and branch leaves one copy of it after the merge.

    This test verifies the expected behavior when:
    1. The base schema (internal + core) is initialized
    2. A branch is created
    3. A user schema (CAR_SCHEMA) is loaded on the default branch
    4. The same user schema is loaded on the created branch
    5. The merge of the branch succeeds, and the default branch keeps its own schema vertices
    """

    async def test_merge_branch_with_duplicate_schema(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        default_branch: Branch,
        initialize_registry: None,
    ) -> None:
        """Merge the branch - the kinds that the default branch already holds are left out."""
        # Create the branch
        schema_branch = registry.schema.get_schema_branch(name=default_branch.name)
        await registry.schema.update_schema_branch(
            db=db,
            schema=schema_branch.duplicate(),
            branch=default_branch.name,
            limit=schema_branch.node_names + schema_branch.generic_names_without_templates,
            update_db=True,
        )

        branch = await create_branch(db=db, branch_name="schema_duplicate_branch")

        # Load CAR_SCHEMA on the default branch, then the same CAR_SCHEMA on the branch
        schema_root = CAR_SCHEMA.duplicate()
        schema_root.version = "1.0"
        for branch_name in [default_branch.name, branch.name]:
            response = await client.schema.load(
                schemas=[schema_root.model_dump(exclude_unset=True)], branch=branch_name
            )
            assert response.errors == {}

        schema_ids: dict[str, dict[str, str]] = {default_branch.name: {}, branch.name: {}}
        for schema_kind in DUPLICATED_KINDS:
            for branch_name in [default_branch.name, branch.name]:
                schema = registry.schema.get_node_schema(name=schema_kind, branch=branch_name, duplicate=False)
                schema_ids[branch_name][schema_kind] = schema.get_id()
        assert set(schema_ids[default_branch.name].values()).isdisjoint(schema_ids[branch.name].values())

        # The merge succeeds: each kind of the branch has the definition of the kind on the default branch
        assert await client.branch.merge(branch_name=branch.name)

        # The default branch holds one schema vertex for each kind: its own
        for schema_kind in DUPLICATED_KINDS:
            schema = registry.schema.get_node_schema(name=schema_kind, branch=default_branch.name, duplicate=False)
            schema_vertices = await NodeManager.query(
                db=db,
                schema="SchemaNode",
                branch=default_branch,
                filters={"name__value": schema.name, "namespace__value": schema.namespace},
            )
            assert [vertex.id for vertex in schema_vertices] == [schema_ids[default_branch.name][schema_kind]]
        await verify_graph(db=db, kinds=["SchemaNode"])
