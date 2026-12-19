"""A worker reads the schema of a branch as the database holds it, also when its registry holds an older one."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, override

import pytest

from infrahub import lock
from infrahub.core.branch import Branch
from infrahub.core.initialization import create_branch
from infrahub.core.registry import registry
from infrahub.core.schema.manager import SchemaManager
from infrahub.core.schema_change.constants import SCHEMA_CHANGE_BRANCH_SCHEMA_RELOAD_ATTEMPTS
from infrahub.core.schema_change.impact.branch_schema_reader import BranchSchemaReader, BranchSchemaUnsettledError
from infrahub.tasks.registry import WorkerBranchRegistryReloader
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
SIZE: dict[str, Any] = {"name": "size", "kind": "Text", "optional": True}


def build_reader(db: InfrahubDatabase) -> BranchSchemaReader:
    return BranchSchemaReader(
        db=db,
        schema_manager=registry.schema,
        lock_registry=lock.registry,
        registry_reloader=WorkerBranchRegistryReloader(db=db),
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

    async def test_copy_of_the_registry_schema_is_returned_when_its_hash_is_the_stored_one(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, branch: Branch
    ) -> None:
        registry_schema = registry.schema.get_schema_branch(name=default_branch_scope_class.name)
        stored_hash = (await Branch.get_by_name(db=db, name=default_branch_scope_class.name)).active_schema_hash.main
        cached_branch = registry.branch[default_branch_scope_class.name]
        reader = build_reader(db=db)

        state = await reader.read(branch_name=default_branch_scope_class.name)

        assert (state.branch.name, state.branch.active_schema_hash.main) == (
            default_branch_scope_class.name,
            stored_hash,
        )
        assert state.schema_hash == stored_hash == registry_schema.get_hash() == state.schema.get_hash()
        assert registry.schema.get_schema_branch(name=default_branch_scope_class.name) is registry_schema
        assert registry.branch[default_branch_scope_class.name] is cached_branch
        # A reload in this worker changes the schema of the registry in place.
        widget = registry_schema.get(name=WIDGET_KIND, duplicate=False)
        without_color = registry_schema.get(name=WIDGET_KIND, duplicate=True)
        without_color.attributes = [attribute for attribute in without_color.attributes if attribute.name != "color"]
        registry_schema.set(name=WIDGET_KIND, schema=without_color)
        try:
            assert widget_attribute_names(registry_schema) == ["name"]
            assert widget_attribute_names(state.schema) == ["color", "name"]
        finally:
            registry_schema.set(name=WIDGET_KIND, schema=widget)

    async def test_copy_shares_the_node_cache_of_the_registry(self, db: InfrahubDatabase, branch: Branch) -> None:
        registry_schema = registry.schema.get_schema_branch(name=branch.name)

        state = await build_reader(db=db).read(branch_name=branch.name)

        assert state.schema is not registry_schema
        assert state.schema._cache is registry_schema._cache

    async def test_copy_with_own_cache_keeps_its_kinds_when_the_registry_changes_the_schema_of_the_branch_in_place(
        self, db: InfrahubDatabase, branch: Branch
    ) -> None:
        stored_hash = (await Branch.get_by_name(db=db, name=branch.name)).active_schema_hash.main
        schema_manager = SchemaManager()
        registry_schema = registry.schema.get_schema_branch(name=branch.name).duplicate_with_own_cache(name=branch.name)
        schema_manager.set_schema_branch(name=branch.name, schema=registry_schema)
        reader = BranchSchemaReader(
            db=db,
            schema_manager=schema_manager,
            lock_registry=lock.registry,
            registry_reloader=WorkerBranchRegistryReloader(db=db),
        )

        state = await reader.read_with_own_cache(branch_name=branch.name)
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

        state = await reader.read(branch_name=branch.name)

        assert (state.branch.name, state.branch.active_schema_hash.main) == (branch.name, stored_hash)
        assert widget_attribute_names(state.schema) == ["color", "finish", "name"]
        assert state.schema_hash == stored_hash == state.schema.get_hash()
        assert registry.schema.get_schema_branch(name=branch.name).get_hash() == stored_hash
        assert registry.branch[branch.name].active_schema_hash.main == stored_hash
        assert registry.schema.get_schema_branch(name=default_branch_scope_class.name) is older_default_branch_schema
        assert widget_attribute_names(older_default_branch_schema) == ["color", "name"]


async def _branch_whose_registry_schema_is_older(db: InfrahubDatabase, default_branch: Branch) -> Branch:
    """Create a branch, load a schema on it, and leave this worker's registry with the schema from before that load."""
    await store_default_branch_schema(db=db, default_branch=default_branch)
    await load_schema_file(db=db, branch=default_branch, schema_file=widget_file([NAME, COLOR]))
    branch = await create_branch(db=db, branch_name=BRANCH_NAME)
    older_schema = registry.schema.get_schema_branch(name=branch.name).duplicate()
    older_branch = registry.branch[branch.name].model_copy(deep=True)
    await load_schema_file(db=db, branch=branch, schema_file=widget_file([NAME, COLOR, FINISH]))
    registry.schema.set_schema_branch(name=branch.name, schema=older_schema)
    registry.branch[branch.name] = older_branch
    return branch


class ReloadAfterSchemaChange(WorkerBranchRegistryReloader):
    @override
    async def reload(self, *, branch: Branch) -> None:
        other_worker_branch = await Branch.get_by_name(db=self.db, name=branch.name)
        await load_schema_file(
            db=self.db, branch=other_worker_branch, schema_file=widget_file([NAME, COLOR, FINISH, SIZE])
        )
        await super().reload(branch=branch)


class RecordingRegistryReloader:
    def __init__(self) -> None:
        self.reloads: list[str] = []

    async def reload(self, *, branch: Branch) -> None:
        self.reloads.append(branch.name)


async def test_branch_and_schema_hash_come_from_one_read_when_another_worker_loads_a_schema_during_the_reload(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
) -> None:
    branch = await _branch_whose_registry_schema_is_older(db=db, default_branch=default_branch)
    reader = BranchSchemaReader(
        db=db,
        schema_manager=registry.schema,
        lock_registry=lock.registry,
        registry_reloader=ReloadAfterSchemaChange(db=db),
    )

    state = await reader.read(branch_name=branch.name)

    stored_branch = await Branch.get_by_name(db=db, name=branch.name)
    assert state.branch.active_schema_hash.main == state.schema_hash == stored_branch.active_schema_hash.main
    assert state.branch.get_branched_from() == stored_branch.get_branched_from()


async def test_read_of_a_schema_that_changes_after_each_reload_raises(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
) -> None:
    branch = await _branch_whose_registry_schema_is_older(db=db, default_branch=default_branch)
    reloader = RecordingRegistryReloader()
    reader = BranchSchemaReader(
        db=db,
        schema_manager=registry.schema,
        lock_registry=lock.registry,
        registry_reloader=reloader,
    )

    with pytest.raises(
        BranchSchemaUnsettledError,
        match=rf"^The schema of the branch {BRANCH_NAME} changed after each of "
        rf"{SCHEMA_CHANGE_BRANCH_SCHEMA_RELOAD_ATTEMPTS} reloads$",
    ):
        await reader.read(branch_name=branch.name)

    assert reloader.reloads == [branch.name] * SCHEMA_CHANGE_BRANCH_SCHEMA_RELOAD_ATTEMPTS
