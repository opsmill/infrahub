from __future__ import annotations

from collections.abc import Sequence  # noqa: TC003  needed for pydantic
from typing import TYPE_CHECKING, Any, ClassVar, override

from infrahub.core.constants import SCHEMA_UPDATE_NODE_ATTRIBUTE_REMOVE
from infrahub.core.migrations.schema.phases import MigrationPhase
from infrahub.core.schema.derived_kinds import get_kind_with_derived_kinds, get_object_template_kind, get_profile_kind
from infrahub.core.schema.generic_schema import GenericSchema
from infrahub.core.schema.node_schema import NodeSchema

from ..query import AttributeMigrationQuery
from ..query.attribute_remove import AttributeRemoveQuery
from ..query.lineage_set_attribute import LineageSetKeyMigrationQuery, profile_and_template_kinds
from ..shared import GenericAttributeMigration

if TYPE_CHECKING:
    from infrahub.core.path import SchemaPath
    from infrahub.core.schema import MainSchemaTypes


class NodeAttributeRemoveMigrationQuery01(AttributeMigrationQuery, AttributeRemoveQuery):
    name = "migration_node_attribute_remove_01"
    insert_return: bool = False

    def __init__(
        self,
        migration: NodeAttributeRemoveMigration,
        **kwargs: Any,
    ) -> None:
        new_schema = migration.new_schema
        node_kinds = [new_schema.kind]
        kinds_to_ignore: list[str] = []
        if isinstance(new_schema, NodeSchema):
            node_kinds = list(get_kind_with_derived_kinds(node_kind=new_schema.kind))
        elif isinstance(new_schema, GenericSchema):
            # Profile and template nodes carry no label of the generic, so each inheriting kind's are selected by name
            profile_kinds: list[str] = [get_profile_kind(node_kind=new_schema.kind)]
            template_kinds: list[str] = []
            for inheriting_kind in new_schema.used_by:
                if inheriting_kind in migration.kinds_overriding_attribute:
                    kinds_to_ignore.extend((inheriting_kind, get_object_template_kind(node_kind=inheriting_kind)))
                else:
                    profile_kinds.append(get_profile_kind(node_kind=inheriting_kind))
                    template_kinds.append(get_object_template_kind(node_kind=inheriting_kind))
            node_kinds += profile_kinds + template_kinds

        super().__init__(
            migration=migration,
            attribute_name=migration.previous_attribute_schema.name,
            node_kinds=node_kinds,
            kinds_to_ignore=kinds_to_ignore,
            **kwargs,
        )


class NodeAttributeRemoveMigrationQuery02(AttributeMigrationQuery, LineageSetKeyMigrationQuery):
    """Close the owners that profiles and object templates give to the attribute."""

    name = "migration_node_attribute_remove_02"

    def __init__(self, migration: NodeAttributeRemoveMigration, **kwargs: Any) -> None:
        node_kinds, kinds_to_skip = profile_and_template_kinds(
            schema=migration.new_schema, kinds_overriding_attribute=migration.kinds_overriding_attribute
        )
        super().__init__(
            migration=migration,
            node_kinds=node_kinds,
            kinds_to_skip=kinds_to_skip,
            set_key={"attribute": migration.previous_attribute_schema.name},
            **kwargs,
        )


class NodeAttributeRemoveMigration(GenericAttributeMigration):
    phase: ClassVar[MigrationPhase] = MigrationPhase.FIELD_REMOVE
    name: str = SCHEMA_UPDATE_NODE_ATTRIBUTE_REMOVE
    queries: Sequence[type[AttributeMigrationQuery]] = [
        NodeAttributeRemoveMigrationQuery01,
        NodeAttributeRemoveMigrationQuery02,
    ]

    @classmethod
    @override
    def _previous_attribute_name(
        cls,
        schema_path: SchemaPath,
        previous_node_schema: MainSchemaTypes,
        new_node_schema: MainSchemaTypes | None,
    ) -> str | None:
        """Return the name of the removed attribute when the schema before the load holds it."""
        field_name = schema_path.field_name
        if not field_name or previous_node_schema.get_attribute_or_none(name=field_name) is None:
            return None
        return field_name
