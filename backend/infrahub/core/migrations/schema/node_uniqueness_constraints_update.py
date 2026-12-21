from __future__ import annotations

from collections.abc import Sequence  # noqa: TC003  needed for pydantic
from typing import TYPE_CHECKING, ClassVar

from infrahub.core.constants import SchemaPathType
from infrahub.core.migrations.schema.phases import MigrationPhase
from infrahub.core.path import SchemaPath
from infrahub.core.schema.generic_schema import GenericSchema
from infrahub.core.schema.node_schema import NodeSchema
from infrahub.core.validators.enum import ConstraintIdentifier

from ..query import MigrationBaseQuery  # noqa: TC001
from ..shared import (
    AttributeSchemaMigration,
    MigrationInput,
    MigrationResult,
    SchemaMigration,
    find_previous_attribute_schema,
)
from .attribute_supports_generated_schema import (
    ProfilesAttributeAddMigrationQuery,
    ProfilesAttributeRemoveMigrationQuery,
)

if TYPE_CHECKING:
    from infrahub.core.branch.models import Branch


class NodeUniquenessConstraintsUpdateMigration(SchemaMigration):
    phase: ClassVar[MigrationPhase] = MigrationPhase.PROPERTY_UPDATE
    name: str = ConstraintIdentifier.NODE_UNIQUENESS_CONSTRAINTS_UPDATE.value
    queries: Sequence[type[MigrationBaseQuery]] = []

    def _build_attribute_migrations(self) -> list[AttributeSchemaMigration]:
        """Return one migration for each attribute whose support by the profiles changed, or none."""
        if not isinstance(self.new_schema, (NodeSchema, GenericSchema)):
            return []

        attr_migrations: list[AttributeSchemaMigration] = []
        for attr in self.new_schema.attributes:
            prev_attr = find_previous_attribute_schema(previous_schema=self.previous_schema, attribute=attr) or attr
            previous_supports_profiles = self.previous_schema.check_if_attr_supports_profiles(
                attribute_schema=prev_attr
            )
            new_supports_profiles = self.new_schema.check_if_attr_supports_profiles(attribute_schema=attr)

            if not self.new_schema.generate_profile or previous_supports_profiles == new_supports_profiles:
                continue

            attr_migrations.append(
                AttributeSchemaMigration(
                    name=f"node.uniqueness_constraints.update.{attr.name}",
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
