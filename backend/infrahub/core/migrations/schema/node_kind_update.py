from __future__ import annotations

from collections.abc import Sequence  # noqa: TC003  needed for pydantic
from typing import TYPE_CHECKING, Any, ClassVar, Self

from pydantic import Field

from infrahub.core.constants import SchemaPathType
from infrahub.core.migrations.schema.phases import MigrationPhase
from infrahub.core.path import SchemaPath

from ..query import MigrationQuery
from ..query.node_duplicate import NodeDuplicateQuery, SchemaNodeInfo
from ..shared import (
    MigrationInput,
    MigrationResult,
    SchemaMigration,
    find_inherited_attribute_before,
    find_previous_attribute_schema,
)
from .node_attribute_add import NodeAttributeAddMigration

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema import MainSchemaTypes
    from infrahub.core.schema.attribute_schema import AttributeSchema
    from infrahub.core.schema.schema_branch import SchemaBranch

    from ..query import MigrationBaseQuery


def _schema_node_info(schema: MainSchemaTypes) -> SchemaNodeInfo:
    return SchemaNodeInfo(
        name=schema.name,
        namespace=schema.namespace,
        branch_support=schema.branch.value,
        labels=schema.get_labels(),
        kind=schema.kind,
    )


class NodeKindUpdateMigrationQuery01(MigrationQuery, NodeDuplicateQuery):
    name = "migration_node_kind_update_01"

    def __init__(
        self,
        migration: SchemaMigration,
        **kwargs: Any,
    ) -> None:
        super().__init__(migration=migration, kind_updates_map=self._build_kind_updates(migration=migration), **kwargs)

    def _build_kind_updates(self, migration: SchemaMigration) -> dict[str, SchemaNodeInfo]:
        kind_updates = {migration.previous_schema.kind: _schema_node_info(schema=migration.new_schema)}

        # The generated Profile/Template kinds never appear in the schema diff, so their vertices
        # are only relabelled as extra populations of the source kind's own migration
        for derived in migration.derived_schemas:
            if derived.previous.kind == derived.new.kind and derived.previous.get_labels() == derived.new.get_labels():
                continue
            kind_updates[derived.previous.kind] = _schema_node_info(schema=derived.new)

        return kind_updates

    def get_nbr_migrations_executed(self) -> int:
        return self.stats.get_counter(name="nodes_created")


class NodeKindUpdateMigration(SchemaMigration):
    phase: ClassVar[MigrationPhase] = MigrationPhase.KIND_UPDATE
    name: str = "node.kind.update"
    queries: Sequence[type[MigrationQuery]] = [NodeKindUpdateMigrationQuery01]
    renamed_inherited_attribute_names: frozenset[str] = Field(
        default_factory=frozenset,
        description=(
            "Names after the load of the attributes that the kind inherited before the load and that the load"
            " renames on their generic"
        ),
    )

    @classmethod
    def from_schemas(cls, schema_path: SchemaPath, previous_schema: SchemaBranch, new_schema: SchemaBranch) -> Self:
        """Build the migration from the schemas before and after the load.

        The inherited attributes that the load renames on their generic are read from the generics, because the
        inherited attribute of a kind has no ID of its own that links its names before and after the load.
        """
        migration = super().from_schemas(
            schema_path=schema_path, previous_schema=previous_schema, new_schema=new_schema
        )
        new_node_schema = migration.new_node_schema
        if new_node_schema is not None:
            migration.renamed_inherited_attribute_names = frozenset(
                attribute.name
                for attribute in new_node_schema.attributes
                if attribute.inherited
                and find_inherited_attribute_before(
                    previous_schema=previous_schema,
                    new_schema=new_schema,
                    previous_node_schema=migration.previous_schema,
                    new_node_schema=new_node_schema,
                    attribute=attribute,
                )
                is not None
            )
        return migration

    async def execute(
        self,
        migration_input: MigrationInput,
        branch: Branch,
        queries: Sequence[type[MigrationBaseQuery]] | None = None,
    ) -> MigrationResult:
        result = await super().execute(migration_input=migration_input, branch=branch, queries=queries)
        if result.errors:
            return result

        for sub_migration in self._build_attribute_add_migrations():
            sub_result = await sub_migration.execute(migration_input=migration_input, branch=branch)
            result.errors.extend(sub_result.errors)
            result.nbr_migrations_executed += sub_result.nbr_migrations_executed
            if result.errors:
                break

        return result

    async def build_queries(self, migration_input: MigrationInput, branch: Branch) -> list[MigrationBaseQuery]:
        """Build the queries of the kind update, then the queries that add the newly inherited attributes."""
        queries = await super().build_queries(migration_input=migration_input, branch=branch)
        for sub_migration in self._build_attribute_add_migrations():
            queries.extend(await sub_migration.build_queries(migration_input=migration_input, branch=branch))
        return queries

    def _build_attribute_add_migrations(self) -> list[NodeAttributeAddMigration]:
        """Return the migrations that add the newly inherited attributes to the existing nodes."""
        return [
            NodeAttributeAddMigration(
                new_node_schema=self.new_node_schema,
                previous_node_schema=self.previous_node_schema,
                schema_path=SchemaPath(
                    path_type=SchemaPathType.ATTRIBUTE,
                    schema_kind=self.new_schema.kind,
                    field_name=attribute.name,
                ),
                force_inherited=True,
            )
            for attribute in self._newly_inherited_attributes()
        ]

    def _newly_inherited_attributes(self) -> list[AttributeSchema]:
        """Return the inherited attributes that have a name the kind did not hold and that continue no attribute of the kind."""
        return [
            attribute
            for attribute in sorted(self.new_schema.attributes, key=lambda attribute: attribute.name)
            if attribute.inherited
            and attribute.name not in self.renamed_inherited_attribute_names
            and find_previous_attribute_schema(previous_schema=self.previous_schema, attribute=attribute) is None
        ]
