"""A worker reads the schema of a branch as the database holds it, also when its registry holds an older one."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.branch import Branch
from infrahub.core.initialization import create_branch
from infrahub.core.registry import registry
from infrahub.core.schema_change.staging.branch_schema_reader import BranchSchemaReader
from tests.component.core.schema_change.helpers import load_schema_file
from tests.helpers.schema_load import store_default_branch_schema, widget_file

if TYPE_CHECKING:
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

WIDGET_KIND = "TestingWidget"
BRANCH_NAME = "widget-colors"
NAME: dict[str, Any] = {"name": "name", "kind": "Text", "unique": True}
COLOR: dict[str, Any] = {"name": "color", "kind": "Text", "optional": True}
FINISH: dict[str, Any] = {"name": "finish", "kind": "Text", "optional": True}


def widget_attribute_names(schema: SchemaBranch) -> list[str]:
    return sorted(attribute.name for attribute in schema.get(name=WIDGET_KIND, duplicate=False).attributes)


class TestBranchSchemaReader:
    """The tests share one stored schema and run in order: the last one loads a schema on the branch."""

    @pytest.fixture(scope="class")
    async def branch(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> Branch:
        """Store the schema of the default branch with the widget kind, and create a branch from it."""
        await store_default_branch_schema(db=db, default_branch=default_branch_scope_class)
        await load_schema_file(db=db, branch=default_branch_scope_class, schema_file=widget_file([NAME, COLOR]))
        return await create_branch(db=db, branch_name=BRANCH_NAME)

    async def test_registry_schema_is_returned_when_its_hash_is_the_stored_one(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, branch: Branch
    ) -> None:
        registry_schema = registry.schema.get_schema_branch(name=default_branch_scope_class.name)
        stored_hash = (await Branch.get_by_name(db=db, name=default_branch_scope_class.name)).active_schema_hash.main
        reader = BranchSchemaReader(db=db, schema_manager=registry.schema)

        state = await reader.read(branch=default_branch_scope_class)

        assert state.schema is registry_schema
        assert state.schema_hash == stored_hash == registry_schema.get_hash()
        assert registry.schema.get_schema_branch(name=default_branch_scope_class.name) is registry_schema

    async def test_stored_schema_is_loaded_into_the_registry_when_the_registry_holds_an_older_one(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, branch: Branch
    ) -> None:
        older_schema = registry.schema.get_schema_branch(name=branch.name).duplicate()
        older_default_branch_schema = registry.schema.get_schema_branch(name=default_branch_scope_class.name)
        await load_schema_file(db=db, branch=branch, schema_file=widget_file([NAME, COLOR, FINISH]))
        stored_hash = (await Branch.get_by_name(db=db, name=branch.name)).active_schema_hash.main
        # Another worker loaded the schema, and this one did not refresh its registry.
        registry.schema.set_schema_branch(name=branch.name, schema=older_schema)
        older_hash = older_schema.get_hash()
        assert older_hash != stored_hash
        assert widget_attribute_names(older_schema) == ["color", "name"]
        reader = BranchSchemaReader(db=db, schema_manager=registry.schema)

        state = await reader.read(branch=branch)

        assert widget_attribute_names(state.schema) == ["color", "finish", "name"]
        assert state.schema_hash == stored_hash == state.schema.get_hash()
        assert registry.schema.get_schema_branch(name=branch.name) is state.schema
        assert registry.schema.get_schema_branch(name=default_branch_scope_class.name) is older_default_branch_schema
        assert widget_attribute_names(older_default_branch_schema) == ["color", "name"]
