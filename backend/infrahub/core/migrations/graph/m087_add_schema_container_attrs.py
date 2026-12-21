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

SCHEMA_ATTRIBUTES_BY_KIND = (
    ("SchemaNode", "containers"),
    ("SchemaGeneric", "containers"),
    ("SchemaAttribute", "container"),
    ("SchemaRelationship", "container"),
)


class Migration087(InternalSchemaMigration):
    """Add `containers` to the stored schema nodes and generics, and `container` to their attributes and relationships."""

    name: str = "087_add_schema_container_attrs"
    description: str = (
        "Add the containers attribute to the stored schema nodes and generics, "
        "and the container attribute to the stored schema attributes and relationships"
    )
    minimum_version: int = 86

    @classmethod
    def init(cls, **kwargs: Any) -> Self:
        internal_schema = build_internal_schema_branch()

        migrations = []
        for kind, attribute_name in SCHEMA_ATTRIBUTES_BY_KIND:
            schema = internal_schema.get_node(name=kind)
            migrations.append(
                NodeAttributeAddMigration(
                    new_node_schema=schema,
                    previous_node_schema=schema,
                    schema_path=SchemaPath(
                        schema_kind=kind, path_type=SchemaPathType.ATTRIBUTE, field_name=attribute_name
                    ),
                )
            )
        return cls(migrations=migrations, **kwargs)

    async def validate_migration(self, db: InfrahubDatabase) -> MigrationResult:  # noqa: ARG002
        return MigrationResult()
