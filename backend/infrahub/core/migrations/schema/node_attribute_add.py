from __future__ import annotations

from collections.abc import Sequence  # noqa: TC003  needed for pydantic
from typing import TYPE_CHECKING, Any, ClassVar, Self

from infrahub.core import registry
from infrahub.core.constants import SCHEMA_UPDATE_NODE_ATTRIBUTE_ADD, SchemaPathType
from infrahub.core.migrations.schema.phases import MigrationPhase
from infrahub.core.node.resource_manager.number_pool import CoreNumberPool
from infrahub.core.path import SchemaPath
from infrahub.core.query.node import NodeGetListQuery
from infrahub.core.schema.generic_schema import GenericSchema
from infrahub.core.schema.node_schema import NodeSchema
from infrahub.log import get_logger
from infrahub.pools.existing_node_numbers import build_existing_node_number_allocator
from infrahub.pools.number_pool_locker import NumberPoolLock
from infrahub.pools.number_pool_repository import NumberPoolRepository
from infrahub.pools.schema_number_pool_upserter import SchemaNumberPoolUpserter
from infrahub.tasks.registry import update_branch_registry

from ..query import AttributeMigrationQuery, MigrationBaseQuery
from ..query.attribute_add import AttributeAddQuery
from ..shared import (
    MigrationInput,
    MigrationResult,
    find_inherited_attribute_before,
    find_previous_attribute_schema,
)
from .attribute_supports_generated_schema import ProfileAttributeMigration

if TYPE_CHECKING:
    from infrahub.core.schema import MainSchemaTypes
    from infrahub.core.schema.attribute_schema import AttributeSchema
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

    from ...branch import Branch

log = get_logger()


def _find_attribute_held_before(
    previous_schema: MainSchemaTypes, new_schema: MainSchemaTypes, attribute: AttributeSchema
) -> AttributeSchema | None:
    """Return the attribute that the kind held before the load and that the given attribute of the kind continues.

    An attribute found by its name is not returned when the kind keeps it under another name after the load, because
    the given attribute is then another attribute that took the name.
    """
    previous_attribute = find_previous_attribute_schema(previous_schema=previous_schema, attribute=attribute)
    if previous_attribute is None or not previous_attribute.id:
        return previous_attribute
    for new_attribute in new_schema.attributes:
        if new_attribute.id == previous_attribute.id and new_attribute.name != attribute.name:
            return None
    return previous_attribute


class NodeAttributeAddMigrationQuery01(AttributeMigrationQuery, AttributeAddQuery):
    name = "migration_node_attribute_add_01"

    def _get_node_kinds(self, migration: ProfileAttributeMigration) -> list[str]:
        schema = migration.new_schema
        new_attribute_schema = migration.new_attribute_schema
        schema_kinds = [schema.kind]
        if not isinstance(schema, (NodeSchema, GenericSchema)):
            return schema_kinds
        # The profile and template schemas of a kind that defines the attribute itself follow its own attribute.
        inheriting_kinds = (
            [kind for kind in schema.used_by if kind not in migration.kinds_overriding_attribute]
            if isinstance(schema, GenericSchema)
            else []
        )
        if schema.check_if_attr_supports_profiles(attribute_schema=new_attribute_schema):
            schema_kinds.append(f"Profile{schema.kind}")
            schema_kinds.extend([f"Profile{kind}" for kind in inheriting_kinds])
        if new_attribute_schema.support_templates:
            # Every template node of an inheriting kind has the label of the generic's template kind.
            if isinstance(schema, NodeSchema):
                schema_kinds.append(f"Template{schema.kind}")
            schema_kinds.extend([f"Template{kind}" for kind in inheriting_kinds])
        return schema_kinds

    def __init__(
        self,
        migration: ProfileAttributeMigration,
        **kwargs: Any,
    ) -> None:
        node_kinds = self._get_node_kinds(migration=migration)
        super().__init__(
            migration=migration,
            node_kinds=node_kinds,
            attribute_name=migration.new_attribute_schema.name,
            attribute_kind=migration.new_attribute_schema.kind,
            branch_support=migration.new_attribute_schema.get_branch().value,
            default_value=migration.new_attribute_schema.default_value,
            **kwargs,
        )


class NodeAttributeAddMigration(ProfileAttributeMigration):
    phase: ClassVar[MigrationPhase] = MigrationPhase.ATTRIBUTE_ADD
    name: str = SCHEMA_UPDATE_NODE_ATTRIBUTE_ADD
    queries: Sequence[type[MigrationBaseQuery]] = [NodeAttributeAddMigrationQuery01]
    force_inherited: bool = False

    @classmethod
    def from_schemas(cls, schema_path: SchemaPath, previous_schema: SchemaBranch, new_schema: SchemaBranch) -> Self:
        """Build the migration from the schemas before and after the load.

        An inherited attribute is forced when the kind did not hold it before the load, its generic already held it
        and the migration that renames the kind or changes its generics does not add it, because the load then has
        no other migration that gives the attribute to the nodes of the kind.
        """
        migration = super().from_schemas(
            schema_path=schema_path, previous_schema=previous_schema, new_schema=new_schema
        )
        if migration._is_inherited_without_another_addition(previous_schema=previous_schema, new_schema=new_schema):
            migration.force_inherited = True
        return migration

    def _is_inherited_without_another_addition(self, previous_schema: SchemaBranch, new_schema: SchemaBranch) -> bool:
        if not isinstance(self.new_node_schema, NodeSchema) or not self.schema_path.field_name:
            return False
        new_attribute = self.new_node_schema.get_attribute_or_none(name=self.schema_path.field_name)
        if new_attribute is None or not new_attribute.inherited:
            return False
        held_before = _find_attribute_held_before(
            previous_schema=self.previous_schema, new_schema=self.new_node_schema, attribute=new_attribute
        ) or find_inherited_attribute_before(
            previous_schema=previous_schema,
            new_schema=new_schema,
            previous_node_schema=self.previous_schema,
            new_node_schema=self.new_node_schema,
            attribute=new_attribute,
        )
        if held_before is not None or self._is_added_with_the_kind_update(attribute=new_attribute):
            return False
        for generic_kind in self.new_node_schema.inherit_from:
            if not new_schema.has(name=generic_kind):
                continue
            generic_attribute = new_schema.get(name=generic_kind, duplicate=False).get_attribute_or_none(
                name=new_attribute.name
            )
            previous_generic_schema = self.get_previous_node_schema(
                schema_path=SchemaPath(path_type=SchemaPathType.NODE, schema_kind=generic_kind),
                previous_schema=previous_schema,
                new_schema=new_schema,
            )
            if generic_attribute is None or previous_generic_schema is None:
                continue
            if (
                find_previous_attribute_schema(previous_schema=previous_generic_schema, attribute=generic_attribute)
                is not None
            ):
                return True
        return False

    def _is_added_with_the_kind_update(self, attribute: AttributeSchema) -> bool:
        """Return whether the load renames the kind or changes its generics, and that migration adds the attribute.

        That migration runs before the renames, so it does not add an attribute whose name the kind still holds.
        """
        previous_node_schema = self.previous_node_schema
        if not isinstance(previous_node_schema, NodeSchema) or not isinstance(self.new_node_schema, NodeSchema):
            return False
        has_kind_update = (
            previous_node_schema.kind != self.new_node_schema.kind
            or previous_node_schema.inherit_from != self.new_node_schema.inherit_from
        )
        return (
            has_kind_update
            and find_previous_attribute_schema(previous_schema=previous_node_schema, attribute=attribute) is None
        )

    def get_queries_to_run(
        self,
        migration_input: MigrationInput,  # noqa: ARG002
    ) -> Sequence[type[MigrationBaseQuery]]:
        """Return the queries of the migration, or none for an inherited attribute that is not forced."""
        if self.new_attribute_schema.inherited is True and not self.force_inherited:
            return []
        return self.queries

    async def execute(
        self,
        migration_input: MigrationInput,
        branch: Branch,
        queries: Sequence[type[MigrationBaseQuery]] | None = None,
    ) -> MigrationResult:
        if not self.get_queries_to_run(migration_input=migration_input):
            return MigrationResult()
        return await super().execute(migration_input=migration_input, branch=branch, queries=queries)

    async def execute_post_queries(
        self,
        migration_input: MigrationInput,
        result: MigrationResult,
        branch: Branch,
    ) -> MigrationResult:
        if self.new_attribute_schema.kind != "NumberPool":
            return result

        db = migration_input.db
        at = migration_input.at

        # A migration can run on a worker still holding the schema from before the load, which the load already saved.
        await update_branch_registry(db=db, branch=branch)
        upserter = SchemaNumberPoolUpserter(
            db=db,
            schema_manager=registry.schema,
            range_store_factory=NumberPoolRepository,
        )
        number_pool = await upserter.upsert_number_pool(
            schema_node=self.new_schema,
            attribute=self.new_attribute_schema,
            branch_name=branch.name,
            at=at,
            user_id=migration_input.user_id,
            schema_branch=migration_input.get_new_schema_branch(),
        )

        await update_branch_registry(db=db, branch=branch)
        if not isinstance(number_pool, CoreNumberPool):
            raise TypeError(f"expected a number pool node for {self.new_schema.kind}.{self.new_attribute_schema.name}")

        async def allocate_numbers(db: InfrahubDatabase) -> None:
            allocator = build_existing_node_number_allocator(db=db, branch=branch)
            filters = {"ids": list(migration_input.node_ids)} if migration_input.node_ids is not None else None
            node_query = await NodeGetListQuery.init(db=db, schema=self.new_schema, branch=branch, filters=filters)
            await node_query.execute(db=db)
            node_ids = node_query.get_node_ids()

            async def allocate() -> None:
                await allocator.allocate(
                    pool=number_pool,
                    attribute=self.new_attribute_schema,
                    kind=self.new_schema.kind,
                    node_ids=node_ids,
                    branch=branch,
                    at=at,
                    user_id=migration_input.user_id,
                )

            # A kind without nodes allocates nothing, so it must not wait for the writes holding the pool.
            if not node_ids:
                await allocate()
                return
            async with NumberPoolLock(db=db).changing(pool_id=number_pool.get_id(), pool_name=number_pool.name.value):
                await allocate()

        if db.is_transaction:
            await allocate_numbers(db=db)
        else:
            async with db.start_transaction() as dbt:
                await allocate_numbers(db=dbt)

        return result
