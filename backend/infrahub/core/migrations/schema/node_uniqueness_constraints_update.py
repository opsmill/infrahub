from __future__ import annotations

from collections.abc import Sequence  # noqa: TC003  needed for pydantic
from typing import TYPE_CHECKING, ClassVar, Self

from pydantic import Field

from infrahub.core.constants import SchemaPathType
from infrahub.core.migrations.schema.phases import MigrationPhase
from infrahub.core.path import SchemaPath
from infrahub.core.schema.generic_schema import GenericSchema
from infrahub.core.schema.node_schema import NodeSchema
from infrahub.core.validators.enum import ConstraintIdentifier

from ..query import MigrationBaseQuery  # noqa: TC001
from ..shared import (
    MigrationInput,
    MigrationResult,
    SchemaMigration,
    find_previous_attribute_schema,
)
from .attribute_supports_generated_schema import (
    ProfileAttributeMigration,
    ProfilesAttributeAddMigrationQuery,
    ProfilesAttributeRemoveMigrationQuery,
)

if TYPE_CHECKING:
    from infrahub.core.branch.models import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch


class NodeUniquenessConstraintsUpdateMigration(SchemaMigration):
    phase: ClassVar[MigrationPhase] = MigrationPhase.PROPERTY_UPDATE
    name: str = ConstraintIdentifier.NODE_UNIQUENESS_CONSTRAINTS_UPDATE.value
    queries: Sequence[type[MigrationBaseQuery]] = []
    kinds_overriding_attributes: dict[str, frozenset[str]] = Field(
        default_factory=dict,
        description=(
            "For each attribute of the path's generic, the kinds inheriting the generic that define their own attribute"
            " with that name after the load"
        ),
    )

    @classmethod
    def from_schemas(cls, schema_path: SchemaPath, previous_schema: SchemaBranch, new_schema: SchemaBranch) -> Self:
        """Build the migration from the schemas before and after the load.

        The overriding kinds are read from the schema after the load, because the profile schema of a kind after the
        load decides whether its profile nodes hold an attribute.
        """
        migration = super().from_schemas(
            schema_path=schema_path, previous_schema=previous_schema, new_schema=new_schema
        )
        if isinstance(migration.new_node_schema, GenericSchema):
            migration.kinds_overriding_attributes = {
                attribute.name: new_schema.get_kinds_overriding_attribute(
                    generic_kind=schema_path.schema_kind, attribute_name=attribute.name
                )
                for attribute in migration.new_node_schema.attributes
            }
        return migration

    def _build_attribute_migrations(self) -> list[ProfileAttributeMigration]:
        """Return one migration for each attribute whose support by the profiles changed, or none."""
        if not isinstance(self.new_schema, (NodeSchema, GenericSchema)):
            return []

        attr_migrations: list[ProfileAttributeMigration] = []
        for attr in self.new_schema.attributes:
            prev_attr = find_previous_attribute_schema(previous_schema=self.previous_schema, attribute=attr) or attr
            previous_supports_profiles = self.previous_schema.check_if_attr_supports_profiles(
                attribute_schema=prev_attr
            )
            new_supports_profiles = self.new_schema.check_if_attr_supports_profiles(attribute_schema=attr)

            if not self.new_schema.generate_profile or previous_supports_profiles == new_supports_profiles:
                continue

            attr_migrations.append(
                ProfileAttributeMigration(
                    name=f"node.uniqueness_constraints.update.{attr.name}",
                    kinds_overriding_attribute=self.kinds_overriding_attributes.get(attr.name, frozenset()),
                    queries=[
                        ProfilesAttributeRemoveMigrationQuery
                        if new_supports_profiles is False
                        else ProfilesAttributeAddMigrationQuery
                    ],
                    new_node_schema=self.new_node_schema,
                    previous_node_schema=self.previous_node_schema,
                    schema_path=SchemaPath(
                        path_type=SchemaPathType.ATTRIBUTE,
                        schema_kind=self.new_schema.kind,
                        field_name=attr.name,
                    ),
                )
            )
        return attr_migrations

    async def build_queries(self, migration_input: MigrationInput, branch: Branch) -> list[MigrationBaseQuery]:
        """Build the queries of every attribute whose support by the profiles changed."""
        queries: list[MigrationBaseQuery] = []
        for attr_migration in self._build_attribute_migrations():
            queries.extend(await attr_migration.build_queries(migration_input=migration_input, branch=branch))
        return queries

    async def execute(
        self,
        migration_input: MigrationInput,
        branch: Branch,
        queries: Sequence[type[MigrationBaseQuery]] | None = None,  # noqa: ARG002
    ) -> MigrationResult:
        result = MigrationResult()

        for attr_migration in self._build_attribute_migrations():
            attr_result = await attr_migration.execute(migration_input=migration_input, branch=branch)
            result.errors.extend(attr_result.errors)
            result.nbr_migrations_executed += attr_result.nbr_migrations_executed
            if result.errors:
                break

        return result
