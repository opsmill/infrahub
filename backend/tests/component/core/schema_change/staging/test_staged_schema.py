"""A process builds the schema that the staged schema change of a branch would produce again only when either input changed."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from infrahub import lock
from infrahub.core.constants import SYSTEM_USER_ID
from infrahub.core.initialization import create_branch
from infrahub.core.registry import registry
from infrahub.core.schema_change.enums import (
    SchemaChangeInvalidOperationReason,
    SchemaOperationNodeType,
    SchemaOperationSection,
    SchemaOperationType,
)
from infrahub.core.schema_change.factory import build_schema_change_repository, build_staged_schema_provider
from infrahub.core.schema_change.models import StagedOperationProblem
from infrahub.core.schema_change.operations import SchemaOperation
from infrahub.core.schema_change.staging.staged_schema_cache import StagedSchemaCache
from infrahub.core.timestamp import Timestamp
from infrahub.database.validation import verify_graph
from infrahub.exceptions import StagedSchemaChangeInvalidError, StagedSchemaChangeNotFoundError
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
ADD_SIZE = add_widget_attribute(name="size")
REMOVE_MISSING = SchemaOperation(
    operation_type=SchemaOperationType.ELEMENT_REMOVE,
    kind=WIDGET_KIND,
    section=SchemaOperationSection.ATTRIBUTES,
    element_name="missing",
)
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
ADD_RACK = SchemaOperation(
    operation_type=SchemaOperationType.ELEMENT_ADD,
    kind=WIDGET_KIND,
    section=SchemaOperationSection.RELATIONSHIPS,
    element_name="rack",
    value={"name": "rack", "peer": "TestingRack", "cardinality": "one", "optional": True},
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

    async def test_branch_without_a_staged_schema_change_is_refused(
        self, db: InfrahubDatabase, branch: Branch, cache: StagedSchemaCache
    ) -> None:
        with pytest.raises(
            StagedSchemaChangeNotFoundError, match=rf"^No schema change is staged on branch '{BRANCH_NAME}'\.$"
        ):
            await build_provider(db=db, cache=cache).get(branch=branch)

        assert cache.get(branch=BRANCH_NAME) is None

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
        entry = cache.get(branch=BRANCH_NAME)
        assert entry is not None
        assert entry.schema is staged_schema
        assert entry.schema_hash == branch_hash
        assert entry.schema_change_id == schema_change_id

    async def test_second_read_with_the_same_schema_and_staged_schema_change_returns_the_cached_schema(
        self, db: InfrahubDatabase, branch: Branch, cache: StagedSchemaCache
    ) -> None:
        provider = build_provider(db=db, cache=cache)
        first = await provider.get(branch=branch)

        second = await provider.get(branch=branch)

        assert second is first

    async def test_replaced_staged_schema_change_builds_the_schema_again(
        self, db: InfrahubDatabase, branch: Branch, cache: StagedSchemaCache
    ) -> None:
        provider = build_provider(db=db, cache=cache)
        before = await provider.get(branch=branch)
        schema_change_id = await stage(db=db, operations=[ADD_SIZE])

        staged_schema = await provider.get(branch=branch)

        assert staged_schema is not before
        assert widget_attribute_names(staged_schema) == ["color", "name", "size"]
        entry = cache.get(branch=BRANCH_NAME)
        assert entry is not None
        assert entry.schema is staged_schema
        assert entry.schema_change_id == schema_change_id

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
        assert widget_attribute_names(staged_schema) == ["color", "name", "size", "weight"]
        entry = cache.get(branch=BRANCH_NAME)
        assert entry is not None
        assert entry.schema_change_id == before_entry.schema_change_id
        assert entry.schema_hash == registry.schema.get_schema_branch(name=BRANCH_NAME).get_hash()
        assert entry.schema_hash != before_entry.schema_hash

    async def test_two_processes_each_return_the_new_schema_after_a_replacement_through_the_other(
        self, db: InfrahubDatabase, branch: Branch
    ) -> None:
        first_cache = StagedSchemaCache()
        second_cache = StagedSchemaCache()
        first = build_provider(db=db, cache=first_cache)
        second = build_provider(db=db, cache=second_cache)
        await first.get(branch=branch)
        await second.get(branch=branch)

        await stage(db=db, operations=[ADD_FINISH])
        first_cache.clear(branch=BRANCH_NAME)
        assert widget_attribute_names(await second.get(branch=branch)) == ["color", "finish", "name", "weight"]

        await stage(db=db, operations=[ADD_SIZE])
        second_cache.clear(branch=BRANCH_NAME)
        assert widget_attribute_names(await first.get(branch=branch)) == ["color", "name", "size", "weight"]

    async def test_operation_that_no_longer_fits_is_refused_with_the_operation(
        self, db: InfrahubDatabase, branch: Branch, cache: StagedSchemaCache
    ) -> None:
        await stage(db=db, operations=[ADD_FINISH, REMOVE_MISSING])

        with pytest.raises(
            StagedSchemaChangeInvalidError,
            match=(
                rf"^The operation at position 1 of the schema change staged on branch '{BRANCH_NAME}' no longer fits "
                r"the schema of the branch \(element_removed\)\. Stage the file again against the current schema of the "
                r"branch, or discard the staged schema change\.$"
            ),
        ) as raised:
            await build_provider(db=db, cache=cache).get(branch=branch)

        assert raised.value.invalid_operations == (
            StagedOperationProblem(
                position=1, reason=SchemaChangeInvalidOperationReason.ELEMENT_REMOVED, current_value=None
            ),
        )
        assert raised.value.schema_error is None

    async def test_operations_that_produce_a_schema_that_is_not_valid_are_refused_with_the_error(
        self, db: InfrahubDatabase, branch: Branch, cache: StagedSchemaCache
    ) -> None:
        await stage(db=db, operations=[ADD_RACK])

        with pytest.raises(
            StagedSchemaChangeInvalidError,
            match=(
                rf"^The schema change staged on branch '{BRANCH_NAME}' would produce a schema that is not valid: "
                r"Unable to find the schema 'TestingRack' in the registry\. Stage the file again against the current "
                r"schema of the branch, or discard the staged schema change\.$"
            ),
        ) as raised:
            await build_provider(db=db, cache=cache).get(branch=branch)

        assert raised.value.invalid_operations == ()
        assert raised.value.schema_error == "Unable to find the schema 'TestingRack' in the registry"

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
