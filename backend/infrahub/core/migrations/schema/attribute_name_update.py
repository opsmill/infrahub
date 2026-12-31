from __future__ import annotations

from collections.abc import Sequence  # noqa: TC003  needed for pydantic
from typing import TYPE_CHECKING, Any, ClassVar, override

from infrahub.core.migrations.schema.phases import MigrationPhase
from infrahub.core.schema.derived_kinds import get_object_template_kind, get_profile_kind
from infrahub.core.schema.generic_schema import GenericSchema

from ..query import AttributeMigrationQuery
from ..query.attribute_rename import AttributeInfo, AttributeRenameQuery
from ..query.lineage_set_attribute import LineageSetKeyMigrationQuery, profile_and_template_kinds
from ..shared import GenericAttributeMigration, find_previous_attribute_schema

if TYPE_CHECKING:
    from infrahub.core.path import SchemaPath
    from infrahub.core.schema import MainSchemaTypes


class AttributeNameUpdateMigrationQuery01(AttributeMigrationQuery, AttributeRenameQuery):
    name = "migration_attribute_name_update_01"

    def __init__(
        self,
        migration: AttributeNameUpdateMigration,
        **kwargs: Any,
    ) -> None:
        new_attr = AttributeInfo(
            name=migration.new_attribute_schema.name,
            node_kind=migration.new_schema.kind,
            branch_support=migration.new_attribute_schema.get_branch().value,
        )

        # For inherited attributes, id is None but source_attribute_id contains the generic's attribute ID
        attr_id = migration.new_attribute_schema.id or migration.new_attribute_schema.source_attribute_id
        if not attr_id:
            raise ValueError("The Id is not defined on new_attribute_schema")
        prev_attr_schema = migration.previous_schema.get_attribute_by_id(id=attr_id)

        previous_attr = AttributeInfo(
            name=prev_attr_schema.name,
            # The kind rename runs in an earlier phase, so the nodes already carry the new kind
            node_kind=migration.new_schema.kind,
            branch_support=prev_attr_schema.get_branch().value,
        )

        super().__init__(migration=migration, new_attr=new_attr, previous_attr=previous_attr, **kwargs)

        new_schema = migration.new_schema
        if isinstance(new_schema, GenericSchema):
            # Profile nodes carry no label of the generic, so each inheriting kind's profile kind is selected by name
            for inheriting_kind in new_schema.used_by:
                if inheriting_kind in migration.kinds_overriding_attribute:
                    self.kinds_to_ignore.extend((inheriting_kind, get_object_template_kind(node_kind=inheriting_kind)))
                else:
                    self.selection_kinds.append(get_profile_kind(node_kind=inheriting_kind))

    def get_nbr_migrations_executed(self) -> int:
        return self.stats.get_counter(name="nodes_created")


class AttributeNameUpdateMigrationQuery02(AttributeMigrationQuery, LineageSetKeyMigrationQuery):
    """Move the owners that profiles and object templates give to the attribute to its new name."""

    name = "migration_attribute_name_update_02"

    def __init__(self, migration: AttributeNameUpdateMigration, **kwargs: Any) -> None:
        attr_id = migration.new_attribute_schema.id or migration.new_attribute_schema.source_attribute_id
        if not attr_id:
            raise ValueError("The Id is not defined on new_attribute_schema")
        node_kinds, kinds_to_skip = profile_and_template_kinds(
            schema=migration.new_schema, kinds_overriding_attribute=migration.kinds_overriding_attribute
        )
        super().__init__(
            migration=migration,
            node_kinds=node_kinds,
            kinds_to_skip=kinds_to_skip,
            set_key={"attribute": migration.previous_schema.get_attribute_by_id(id=attr_id).name},
            new_set_key={"attribute": migration.new_attribute_schema.name},
            **kwargs,
        )


class AttributeNameUpdateMigration(GenericAttributeMigration):
    phase: ClassVar[MigrationPhase] = MigrationPhase.ATTRIBUTE_RENAME
    name: str = "attribute.name.update"
    queries: Sequence[type[AttributeMigrationQuery]] = [
        AttributeNameUpdateMigrationQuery01,
        AttributeNameUpdateMigrationQuery02,
    ]

    @classmethod
    @override
    def _previous_attribute_name(
        cls,
        schema_path: SchemaPath,
        previous_node_schema: MainSchemaTypes,
        new_node_schema: MainSchemaTypes | None,
    ) -> str | None:
        """Return the name before the load of the attribute the path names after the load, found by its ID."""
        if new_node_schema is None or not schema_path.field_name:
            return None
        new_attribute = new_node_schema.get_attribute_or_none(name=schema_path.field_name)
        if new_attribute is None:
            return None
        previous_attribute = find_previous_attribute_schema(
            previous_schema=previous_node_schema, attribute=new_attribute
        )
        return previous_attribute.name if previous_attribute else None
