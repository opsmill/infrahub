"""A worker reads the schema of a branch as the database holds it, also when its registry holds an older one."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from infrahub import lock
from infrahub.core.branch import Branch
from infrahub.core.initialization import create_branch
from infrahub.core.registry import registry
from infrahub.core.schema.manager import SchemaManager
from infrahub.core.schema_change.staging.branch_schema_reader import BranchSchemaReader
from infrahub.tasks.registry import reload_branch_registry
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


def build_reader(db: InfrahubDatabase) -> BranchSchemaReader:
    return BranchSchemaReader(
        db=db, schema_manager=registry.schema, lock_registry=lock.registry, registry_reloader=reload_branch_registry
    )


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
        cached_branch = registry.branch[default_branch_scope_class.name]
        reader = build_reader(db=db)

        state = await reader.read(branch=default_branch_scope_class)

        assert state.schema is registry_schema
        assert state.schema_hash == stored_hash == registry_schema.get_hash()
        assert registry.schema.get_schema_branch(name=default_branch_scope_class.name) is registry_schema
        assert registry.branch[default_branch_scope_class.name] is cached_branch

    async def test_copy_keeps_its_kinds_when_the_registry_changes_the_schema_of_the_branch_in_place(
        self, db: InfrahubDatabase, branch: Branch
    ) -> None:
        stored_hash = (await Branch.get_by_name(db=db, name=branch.name)).active_schema_hash.main
        schema_manager = SchemaManager()
        registry_schema = registry.schema.get_schema_branch(name=branch.name).duplicate_with_own_cache(name=branch.name)
        schema_manager.set_schema_branch(name=branch.name, schema=registry_schema)
        reader = BranchSchemaReader(
            db=db, schema_manager=schema_manager, lock_registry=lock.registry, registry_reloader=reload_branch_registry
        )

        state = await reader.read_copy(branch=branch)
        widget = registry_schema.get(name=WIDGET_KIND, duplicate=False).model_dump()
        # A refresh of the registry replaces the kinds of its schema in place, and a purge empties its node cache.
        registry_schema.delete(name=WIDGET_KIND)
        registry_schema._cache.clear()

        assert state.schema is not registry_schema
        assert state.schema_hash == stored_hash
        assert state.schema.get(name=WIDGET_KIND, duplicate=False).model_dump() == widget
        assert widget_attribute_names(state.schema) == ["color", "name"]
        assert schema_manager.get_schema_branch(name=branch.name) is registry_schema

    async def test_stored_schema_is_loaded_into_the_registry_when_the_registry_holds_an_older_one(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, branch: Branch
    ) -> None:
        older_schema = registry.schema.get_schema_branch(name=branch.name).duplicate()
        older_branch = registry.branch[branch.name].model_copy(deep=True)
        older_default_branch_schema = registry.schema.get_schema_branch(name=default_branch_scope_class.name)
        await load_schema_file(db=db, branch=branch, schema_file=widget_file([NAME, COLOR, FINISH]))
        stored_hash = (await Branch.get_by_name(db=db, name=branch.name)).active_schema_hash.main
        # Another worker loaded the schema, and this one did not refresh its registry.
        registry.schema.set_schema_branch(name=branch.name, schema=older_schema)
        registry.branch[branch.name] = older_branch
        older_hash = older_schema.get_hash()
        assert older_branch.active_schema_hash.main == older_hash != stored_hash
        assert widget_attribute_names(older_schema) == ["color", "name"]
        reader = build_reader(db=db)

        state = await reader.read(branch=branch)

        assert widget_attribute_names(state.schema) == ["color", "finish", "name"]
        assert state.schema_hash == stored_hash == state.schema.get_hash()
        assert registry.schema.get_schema_branch(name=branch.name) is state.schema
        assert registry.branch[branch.name].active_schema_hash.main == stored_hash
        assert registry.schema.get_schema_branch(name=default_branch_scope_class.name) is older_default_branch_schema
        assert widget_attribute_names(older_default_branch_schema) == ["color", "name"]
