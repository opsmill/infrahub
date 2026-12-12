from __future__ import annotations

from collections.abc import Sequence  # noqa: TC003  needed for pydantic
from typing import TYPE_CHECKING, Any, ClassVar

from infrahub.core.migrations.query.attribute_remove import AttributeRemoveQuery
from infrahub.core.migrations.schema.phases import MigrationPhase
from infrahub.core.schema.generic_schema import GenericSchema
from infrahub.core.schema.node_schema import NodeSchema

from ..query import AttributeMigrationQuery, MigrationBaseQuery
from ..query.attribute_add import AttributeAddQuery
from ..shared import AttributeSchemaMigration, MigrationInput, MigrationResult

if TYPE_CHECKING:
    from infrahub.core.branch.models import Branch
    from infrahub.core.schema import MainSchemaTypes


def _get_profile_node_kinds(schema: MainSchemaTypes) -> list[str]:
    if not isinstance(schema, (NodeSchema, GenericSchema)):
        return [schema.kind]
    schema_kinds = [f"Profile{schema.kind}"]
    if isinstance(schema, GenericSchema) and schema.used_by:
        schema_kinds += [f"Profile{kind}" for kind in schema.used_by]
    return schema_kinds


def _get_template_node_kinds(schema: MainSchemaTypes) -> list[str]:
    if not isinstance(schema, (NodeSchema, GenericSchema)):
        return [schema.kind]
    schema_kinds = [f"Template{schema.kind}"]
    if isinstance(schema, GenericSchema) and schema.used_by:
        schema_kinds += [f"Template{kind}" for kind in schema.used_by]
    return schema_kinds


class ProfilesAttributeAddMigrationQuery(AttributeMigrationQuery, AttributeAddQuery):
    name = "migration_profiles_attribute_add"

    def __init__(
        self,
        migration: AttributeSchemaMigration,
        **kwargs: Any,
    ) -> None:
        node_kinds = _get_profile_node_kinds(migration.new_schema)
        super().__init__(
            migration=migration,
            node_kinds=node_kinds,
            attribute_name=migration.new_attribute_schema.name,
            attribute_kind=migration.new_attribute_schema.kind,
            branch_support=migration.new_attribute_schema.get_branch().value,
            default_value=migration.new_attribute_schema.default_value,
            **kwargs,
        )


class ProfilesAttributeRemoveMigrationQuery(AttributeMigrationQuery, AttributeRemoveQuery):
    name = "migration_profiles_attribute_remove"

    def __init__(
        self,
        migration: AttributeSchemaMigration,
        **kwargs: Any,
    ) -> None:
        node_kinds = _get_profile_node_kinds(migration.new_schema)
        super().__init__(
            migration=migration,
            attribute_name=migration.new_attribute_schema.name,
            node_kinds=node_kinds,
            **kwargs,
        )


class TemplatesAttributeAddMigrationQuery(AttributeMigrationQuery, AttributeAddQuery):
    name = "migration_templates_attribute_add"

    def __init__(
        self,
        migration: AttributeSchemaMigration,
        **kwargs: Any,
    ) -> None:
        node_kinds = _get_template_node_kinds(migration.new_schema)
        super().__init__(
            migration=migration,
            node_kinds=node_kinds,
            attribute_name=migration.new_attribute_schema.name,
            attribute_kind=migration.new_attribute_schema.kind,
            branch_support=migration.new_attribute_schema.get_branch().value,
            default_value=migration.new_attribute_schema.default_value,
            **kwargs,
        )


class TemplatesAttributeRemoveMigrationQuery(AttributeMigrationQuery, AttributeRemoveQuery):
    name = "migration_templates_attribute_remove"

    def __init__(
        self,
        migration: AttributeSchemaMigration,
        **kwargs: Any,
    ) -> None:
        node_kinds = _get_template_node_kinds(migration.new_schema)
        super().__init__(
            migration=migration,
            attribute_name=migration.new_attribute_schema.name,
            node_kinds=node_kinds,
            **kwargs,
        )


class AttributeSupportsGeneratedSchemaMigration(AttributeSchemaMigration):
    phase: ClassVar[MigrationPhase] = MigrationPhase.PROPERTY_UPDATE
    name: str = "attribute.supports_generated_schema.update"
    queries: Sequence[type[MigrationBaseQuery]] = []

    def get_queries_to_run(self, migration_input: MigrationInput) -> Sequence[type[MigrationBaseQuery]]:
        """Return the queries for the profiles and templates whose support of the attribute changed, or none."""
        # the attribute is new, so there cannot be existing profiles/templates to update
        previous_attribute_schema = self.previous_version_of_new_attribute_schema
        if previous_attribute_schema is None or previous_attribute_schema.id is None:
            return []

        all_queries: list[type[AttributeMigrationQuery]] = []

        # Check profile support changes
        previous_profile_support_condition = self.previous_schema.check_if_attr_supports_profiles(
            attribute_schema=previous_attribute_schema
        )
        new_profile_support_condition = self.new_schema.check_if_attr_supports_profiles(
            attribute_schema=self.new_attribute_schema
        )
        if (
            isinstance(self.new_schema, (NodeSchema, GenericSchema))
            and self.new_schema.generate_profile
            and previous_profile_support_condition != new_profile_support_condition
        ):
            if new_profile_support_condition:
                all_queries.append(ProfilesAttributeAddMigrationQuery)
            else:
                all_queries.append(ProfilesAttributeRemoveMigrationQuery)

        # Check template support changes
        if (
            isinstance(self.new_schema, NodeSchema)
            and previous_attribute_schema.support_templates != self.new_attribute_schema.support_templates
            and (self.new_schema.generate_template or self._is_sub_template(migration_input=migration_input))
        ):
            if self.new_attribute_schema.support_templates:
                all_queries.append(TemplatesAttributeAddMigrationQuery)
            else:
                all_queries.append(TemplatesAttributeRemoveMigrationQuery)

        return all_queries

    async def execute(
        self,
        migration_input: MigrationInput,
        branch: Branch,
        queries: Sequence[type[MigrationBaseQuery]] | None = None,  # noqa: ARG002
    ) -> MigrationResult:
        all_queries = self.get_queries_to_run(migration_input=migration_input)
        if not all_queries:
            return MigrationResult()

        return await super().execute(migration_input=migration_input, branch=branch, queries=all_queries)

    def _is_sub_template(self, migration_input: MigrationInput) -> bool:
        """Whether the kind has a template kind without generating one itself, as the peer of a templated kind does."""
        return migration_input.get_new_schema_branch().has(name=f"Template{self.new_schema.kind}")
