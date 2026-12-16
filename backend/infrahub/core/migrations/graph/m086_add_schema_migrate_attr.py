from __future__ import annotations

from typing import TYPE_CHECKING, Any, Self

from infrahub.core.constants import SchemaPathType
from infrahub.core.migrations.shared import MigrationResult
from infrahub.core.path import SchemaPath

from ..schema.node_attribute_add import NodeAttributeAddMigration
from ..shared import InternalSchemaMigration
from .load_schema_branch import build_internal_schema_branch

if TYPE_CHECKING:
    from infrahub.database import InfrahubDatabase

SCHEMA_KINDS_WITH_MIGRATE = ("SchemaNode", "SchemaGeneric", "SchemaAttribute", "SchemaRelationship")


class Migration086(InternalSchemaMigration):
    """Add the `migrate` attribute to every stored schema node, generic, attribute and relationship."""

    name: str = "086_add_schema_migrate_attr"
    description: str = "Add the migrate attribute to the stored schema nodes, generics, attributes and relationships"
    minimum_version: int = 85

    @classmethod
    def init(cls, **kwargs: Any) -> Self:
        internal_schema = build_internal_schema_branch()

        migrations = []
        for kind in SCHEMA_KINDS_WITH_MIGRATE:
            schema = internal_schema.get_node(name=kind)
            migrations.append(
                NodeAttributeAddMigration(
                    new_node_schema=schema,
                    previous_node_schema=schema,
                    schema_path=SchemaPath(schema_kind=kind, path_type=SchemaPathType.ATTRIBUTE, field_name="migrate"),
                )
            )
        return cls(migrations=migrations, **kwargs)

    async def validate_migration(self, db: InfrahubDatabase) -> MigrationResult:  # noqa: ARG002
        return MigrationResult()
