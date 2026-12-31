from __future__ import annotations

from collections.abc import Sequence  # noqa: TC003  needed for pydantic
from typing import TYPE_CHECKING, Any, ClassVar, Self

from pydantic import Field

from infrahub.core.migrations.query.attribute_remove import AttributeRemoveQuery
from infrahub.core.migrations.schema.phases import MigrationPhase
from infrahub.core.schema.derived_kinds import get_object_template_kind
from infrahub.core.schema.generic_schema import GenericSchema
from infrahub.core.schema.node_schema import NodeSchema

from ..query import AttributeMigrationQuery, MigrationBaseQuery
from ..query.attribute_add import AttributeAddQuery
from ..shared import AttributeSchemaMigration, MigrationInput, MigrationResult

if TYPE_CHECKING:
    from infrahub.core.branch.models import Branch
    from infrahub.core.path import SchemaPath
    from infrahub.core.schema.schema_branch import SchemaBranch


class ProfileAttributeMigration(AttributeSchemaMigration):
    """A migration of an attribute on profile or template nodes that leaves out some kinds inheriting the path's generic.

    The kinds left out are the ones that define the attribute themselves.
    """

    kinds_overriding_attribute: frozenset[str] = Field(
        default_factory=frozenset,
        description="Kinds inheriting the path's generic that define their own attribute with the path's name after the load",
    )

    @classmethod
    def from_schemas(cls, schema_path: SchemaPath, previous_schema: SchemaBranch, new_schema: SchemaBranch) -> Self:
        """Build the migration from the schemas before and after the load.

        The overriding kinds are read from the schema after the load, because the profile schema and the template
        schema of a kind after the load decide whether its profile nodes and template nodes hold the attribute.
        """
        migration = super().from_schemas(
            schema_path=schema_path, previous_schema=previous_schema, new_schema=new_schema
        )
        if schema_path.field_name:
            migration.kinds_overriding_attribute = new_schema.get_kinds_overriding_attribute(
                generic_kind=schema_path.schema_kind, attribute_name=schema_path.field_name
            )
        return migration


def _get_profile_node_kinds(migration: ProfileAttributeMigration) -> list[str]:
    schema = migration.new_schema
    if not isinstance(schema, (NodeSchema, GenericSchema)):
        return [schema.kind]
    schema_kinds = [f"Profile{schema.kind}"]
    if isinstance(schema, GenericSchema):
        schema_kinds += [
            f"Profile{kind}" for kind in schema.used_by if kind not in migration.kinds_overriding_attribute
        ]
    return schema_kinds


def _get_template_node_kinds(migration: ProfileAttributeMigration) -> list[str]:
    schema = migration.new_schema
    if isinstance(schema, GenericSchema):
        # Every template node of an inheriting kind has the label of the generic's template kind.
        return [
            get_object_template_kind(node_kind=kind)
            for kind in schema.used_by
            if kind not in migration.kinds_overriding_attribute
        ]
    if isinstance(schema, NodeSchema):
        return [get_object_template_kind(node_kind=schema.kind)]
    return [schema.kind]


class ProfilesAttributeAddMigrationQuery(AttributeMigrationQuery, AttributeAddQuery):
    name = "migration_profiles_attribute_add"

    def __init__(
        self,
        migration: ProfileAttributeMigration,
        **kwargs: Any,
    ) -> None:
        node_kinds = _get_profile_node_kinds(migration)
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
        migration: ProfileAttributeMigration,
        **kwargs: Any,
    ) -> None:
        node_kinds = _get_profile_node_kinds(migration)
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
        migration: ProfileAttributeMigration,
        **kwargs: Any,
    ) -> None:
        node_kinds = _get_template_node_kinds(migration)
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
        migration: ProfileAttributeMigration,
        **kwargs: Any,
    ) -> None:
        node_kinds = _get_template_node_kinds(migration)
        super().__init__(
            migration=migration,
            attribute_name=migration.new_attribute_schema.name,
            node_kinds=node_kinds,
            **kwargs,
        )


class AttributeSupportsGeneratedSchemaMigration(ProfileAttributeMigration):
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
            previous_attribute_schema.support_templates != self.new_attribute_schema.support_templates
            and self._has_template_kinds(migration_input=migration_input)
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

    def _has_template_kinds(self, migration_input: MigrationInput) -> bool:
        """Whether the schema after the load holds a template kind whose nodes follow the attribute of the path."""
        if isinstance(self.new_schema, NodeSchema):
            return self.new_schema.generate_template or self._is_sub_template(migration_input=migration_input)
        if isinstance(self.new_schema, GenericSchema):
            new_schema_branch = migration_input.get_new_schema_branch()
            return any(new_schema_branch.has(name=kind) for kind in _get_template_node_kinds(self))
        return False

    def _is_sub_template(self, migration_input: MigrationInput) -> bool:
        """Whether the kind has a template kind without generating one itself, as the peer of a templated kind does."""
        return migration_input.get_new_schema_branch().has(name=f"Template{self.new_schema.kind}")
