from __future__ import annotations

from collections.abc import Sequence  # noqa: TC003  needed for pydantic
from typing import Any, ClassVar

from infrahub.core.constants import SCHEMA_UPDATE_NODE_ATTRIBUTE_REMOVE
from infrahub.core.migrations.schema.phases import MigrationPhase

from ..query import AttributeMigrationQuery
from ..query.attribute_remove import AttributeRemoveQuery
from ..shared import AttributeSchemaMigration


class NodeAttributeRemoveMigrationQuery01(AttributeMigrationQuery, AttributeRemoveQuery):
    name = "migration_node_attribute_remove_01"
    insert_return: bool = False

    def __init__(
        self,
        migration: AttributeSchemaMigration,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            migration=migration,
            attribute_name=migration.previous_attribute_schema.name,
            node_kinds=[migration.new_schema.kind],
            **kwargs,
        )


class NodeAttributeRemoveMigration(AttributeSchemaMigration):
    phase: ClassVar[MigrationPhase] = MigrationPhase.FIELD_REMOVE
    name: str = SCHEMA_UPDATE_NODE_ATTRIBUTE_REMOVE
    queries: Sequence[type[AttributeMigrationQuery]] = [NodeAttributeRemoveMigrationQuery01]
