"""A process builds the schema that the staged schema change of a branch would produce again only when either input changed."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from infrahub import lock
from infrahub.core.constants import SYSTEM_USER_ID
from infrahub.core.initialization import create_branch
from infrahub.core.registry import registry
from infrahub.core.schema_change.enums import (
    SchemaOperationNodeType,
    SchemaOperationSection,
    SchemaOperationType,
)
from infrahub.core.schema_change.factory import build_schema_change_repository, build_staged_schema_provider
from infrahub.core.schema_change.operations import SchemaOperation
from infrahub.core.schema_change.staging.staged_schema_cache import StagedSchemaCache, StagedSchemaEntry
from infrahub.core.timestamp import Timestamp
from infrahub.database.validation import verify_graph
from infrahub.tasks.registry import reload_branch_registry
from tests.component.core.schema_change.helpers import load_schema_file
from tests.helpers.schema_load import kind_definition, schema_file, store_default_branch_schema, widget_file

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.staging.staged_schema import StagedSchemaProvider
    from infrahub.database import InfrahubDatabase

WIDGET_KIND = "TestingWidget"
MAKER_KIND = "TestingMaker"
TAGGED_KIND = "TestingTagged"
BRANCH_NAME = "staged-widgets"
NAME: dict[str, Any] = {"name": "name", "kind": "Text", "unique": True}
COLOR: dict[str, Any] = {"name": "color", "kind": "Text", "optional": True}
WEIGHT: dict[str, Any] = {"name": "weight", "kind": "Number", "optional": True}


def add_widget_attribute(name: str) -> SchemaOperation:
    return SchemaOperation(
        operation_type=SchemaOperationType.ELEMENT_ADD,
        kind=WIDGET_KIND,
        section=SchemaOperationSection.ATTRIBUTES,
        element_name=name,
        value={"name": name, "kind": "Text", "optional": True},
    )


ADD_FINISH = add_widget_attribute(name="finish")
MAKER: dict[str, Any] = {"name": "maker", "peer": MAKER_KIND, "cardinality": "one", "optional": True}
REMOVE_MAKER_RELATIONSHIP = SchemaOperation(
    operation_type=SchemaOperationType.ELEMENT_REMOVE,
    kind=WIDGET_KIND,
    section=SchemaOperationSection.RELATIONSHIPS,
    element_name="maker",
)
REMOVE_MAKER = SchemaOperation(
    operation_type=SchemaOperationType.NODE_REMOVE, kind=MAKER_KIND, node_type=SchemaOperationNodeType.NODE
)
REMOVE_TAGGED = SchemaOperation(
    operation_type=SchemaOperationType.NODE_REMOVE, kind=TAGGED_KIND, node_type=SchemaOperationNodeType.GENERIC
)


def build_provider(db: InfrahubDatabase, cache: StagedSchemaCache) -> StagedSchemaProvider:
    return build_staged_schema_provider(
        db=db,
        schema_manager=registry.schema,
        lock_registry=lock.registry,
        registry_reloader=reload_branch_registry,
        default_branch_name=registry.default_branch,
        cache=cache,
    )


async def stage(db: InfrahubDatabase, operations: Sequence[SchemaOperation]) -> str:
    """Stage the operations on the branch, replacing its staged schema change, and return the ID of the new one."""
    staged = await build_schema_change_repository(db=db).stage_schema_change(
        branch=BRANCH_NAME, operations=operations, at=Timestamp(), user_id=SYSTEM_USER_ID
    )
    assert staged is not None
    return staged.schema_change_id


def widget_attribute_names(schema: SchemaBranch) -> list[str]:
    return sorted(attribute.name for attribute in schema.get(name=WIDGET_KIND, duplicate=False).attributes)


def widget_relationship_names(schema: SchemaBranch) -> list[str]:
    return sorted(relationship.name for relationship in schema.get(name=WIDGET_KIND, duplicate=False).relationships)


class TestStagedSchemaProvider:
    """The tests share one stored schema and run in order: the later ones stage again and load a schema on the branch."""

    @pytest.fixture(scope="class")
    async def branch(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> Branch:
        """Store the schema of the default branch with the widget, its maker and a generic, and create a branch from it."""
        await store_default_branch_schema(db=db, default_branch=default_branch_scope_class)
        await load_schema_file(
            db=db,
            branch=default_branch_scope_class,
            schema_file=schema_file(
                kind_definition("Widget", attributes=[NAME, COLOR], relationships=[MAKER]),
                kind_definition("Maker", attributes=[NAME]),
                generics=[kind_definition("Tagged", attributes=[COLOR])],
            ),
        )
        return await create_branch(db=db, branch_name=BRANCH_NAME)

    @pytest.fixture(scope="class")
    def cache(self) -> StagedSchemaCache:
        return StagedSchemaCache()

    async def test_staged_schema_is_the_schema_that_the_operations_produce_from_the_stored_schema(
        self, db: InfrahubDatabase, branch: Branch, cache: StagedSchemaCache
    ) -> None:
        schema_change_id = await stage(db=db, operations=[ADD_FINISH])
        branch_schema = registry.schema.get_schema_branch(name=BRANCH_NAME)
        branch_hash = branch_schema.get_hash()

        staged_schema = await build_provider(db=db, cache=cache).get(branch=branch)

        assert widget_attribute_names(staged_schema) == ["color", "finish", "name"]
        assert widget_attribute_names(branch_schema) == ["color", "name"]
        assert branch_schema.get_hash() == branch_hash
        assert staged_schema is not branch_schema
        assert sorted(staged_schema.all_names) == sorted(branch_schema.all_names)
        default_branch_hash = registry.schema.get_schema_branch(name=registry.default_branch).get_hash()
        assert cache.get(branch=BRANCH_NAME) == StagedSchemaEntry(
            schema_hash=branch_hash,
            default_branch_schema_hash=default_branch_hash,
            schema_change_id=schema_change_id,
            schema=staged_schema,
        )

    async def test_changed_schema_of_the_branch_builds_the_schema_again(
        self, db: InfrahubDatabase, branch: Branch, cache: StagedSchemaCache
    ) -> None:
        provider = build_provider(db=db, cache=cache)
        before = await provider.get(branch=branch)
        before_entry = cache.get(branch=BRANCH_NAME)
        assert before_entry is not None
        await load_schema_file(db=db, branch=branch, schema_file=widget_file([NAME, COLOR, WEIGHT]))
        await verify_graph(db=db, kinds=[WIDGET_KIND])

        staged_schema = await provider.get(branch=branch)

        assert staged_schema is not before
        assert widget_attribute_names(staged_schema) == ["color", "finish", "name", "weight"]
        entry = cache.get(branch=BRANCH_NAME)
        assert entry is not None
        assert entry.schema_change_id == before_entry.schema_change_id
        assert entry.schema_hash == registry.schema.get_schema_branch(name=BRANCH_NAME).get_hash()
        assert entry.schema_hash != before_entry.schema_hash

    async def test_removed_kinds_and_relationship_are_left_out_of_the_staged_schema(
        self, db: InfrahubDatabase, branch: Branch, cache: StagedSchemaCache
    ) -> None:
        await stage(db=db, operations=[REMOVE_MAKER_RELATIONSHIP, REMOVE_MAKER, REMOVE_TAGGED])
        branch_schema = registry.schema.get_schema_branch(name=BRANCH_NAME)

        staged_schema = await build_provider(db=db, cache=cache).get(branch=branch)

        assert sorted(set(branch_schema.all_names) - set(staged_schema.all_names)) == [
            "ProfileTestingMaker",
            "ProfileTestingTagged",
            MAKER_KIND,
            TAGGED_KIND,
        ]
        assert sorted(set(staged_schema.all_names) - set(branch_schema.all_names)) == []
        assert widget_relationship_names(staged_schema) == ["member_of_groups", "profiles", "subscriber_of_groups"]
        assert widget_relationship_names(branch_schema) == [
            "maker",
            "member_of_groups",
            "profiles",
            "subscriber_of_groups",
        ]
