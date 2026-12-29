from typing import Any

import pytest
from infrahub_sdk import InfrahubClient

from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.initialization import create_branch
from infrahub.core.schema import SchemaRoot
from infrahub.database import InfrahubDatabase
from infrahub.database.validation import verify_graph
from tests.helpers.schema_load import store_default_branch_schema
from tests.helpers.test_app import TestInfrahubApp

WIDGET_KIND = "TestingWidget"
BRANCH_NAME = "rebase-branch"


def _widget_schema(*attribute_names: str) -> dict[str, Any]:
    return {
        "version": "1.0",
        "nodes": [
            {
                "name": "Widget",
                "namespace": "Testing",
                "generate_profile": False,
                "attributes": [{"name": attr, "kind": "Text", "optional": True} for attr in attribute_names],
            }
        ],
    }


class TestSchemaRebase(TestInfrahubApp):
    """Rebase interactions with the schema, sharing a single rebased-branch setup.

    The branch adds ``size`` and main adds ``color`` after the branch is created; rebasing folds
    main's ``color`` into the branch.
    """

    @pytest.fixture(scope="class")
    async def rebased_branch(self, db: InfrahubDatabase, initialize_registry: None, client: InfrahubClient) -> str:
        await store_default_branch_schema(db=db)
        response = await client.schema.load(schemas=[_widget_schema("name")])
        assert not response.errors

        await create_branch(db=db, branch_name=BRANCH_NAME)

        # the branch adds its own attribute
        response = await client.schema.load(schemas=[_widget_schema("name", "size")], branch=BRANCH_NAME)
        assert not response.errors

        # main gains a different attribute after the branch was created
        response = await client.schema.load(schemas=[_widget_schema("name", "color")])
        assert not response.errors

        # rebasing folds main's `color` into the branch
        await client.branch.rebase(branch_name=BRANCH_NAME)
        return BRANCH_NAME

    async def test_rebased_branch_differs_from_the_default_branch_only_by_the_attribute_that_it_added(
        self, db: InfrahubDatabase, default_branch: Branch, rebased_branch: str
    ) -> None:
        branch = await Branch.get_by_name(name=rebased_branch, db=db)
        default_branch_schema = await registry.schema.load_schema_from_db(db=db, branch=default_branch)
        branch_schema = await registry.schema.load_schema_from_db(db=db, branch=branch)

        assert sorted(branch_schema.get_node(name=WIDGET_KIND).attribute_names) == ["color", "name", "size"]
        diff = default_branch_schema.diff(other=branch_schema)
        assert (list(diff.added), list(diff.removed), list(diff.changed)) == ([], [], [WIDGET_KIND])
        attributes = diff.changed[WIDGET_KIND].changed["attributes"]
        assert attributes is not None
        assert (list(attributes.added), list(attributes.removed), list(attributes.changed)) == (["size"], [], [])
        await verify_graph(db=db)

    async def test_schema_load_on_rebased_branch(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        rebased_branch: str,
    ) -> None:
        """Loading a schema on the rebased branch must succeed without core kinds surfacing as changed.

        This test was created to troubleshoot a specific issue in SchemaBranch.process() that resulted
        in CoreProfile attributes showing as illegally changed in the schema diff following a rebase.
        """
        response = await client.schema.load(
            schemas=[_widget_schema("name", "size", "color", "weight")], branch=rebased_branch
        )
        assert not response.errors

        # the diff for a further update excludes CoreProfile (only Widget changes)
        branch = await Branch.get_by_name(name=rebased_branch, db=db)
        branch_schema = registry.schema.get_schema_branch(name=branch.name)
        candidate = branch_schema.duplicate()
        candidate.load_schema(schema=SchemaRoot(**_widget_schema("name", "size", "color", "weight", "depth")))
        candidate.process()
        diff = branch_schema.diff(other=candidate)
        assert "CoreProfile" not in diff.changed, diff.changed.get("CoreProfile")
