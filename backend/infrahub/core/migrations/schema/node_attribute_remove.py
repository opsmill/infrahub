from __future__ import annotations

from collections.abc import Sequence  # noqa: TC003  needed for pydantic
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from infrahub.core.constants import SCHEMA_UPDATE_NODE_ATTRIBUTE_REMOVE
from infrahub.core.migrations.schema.phases import MigrationPhase
from infrahub.core.schema.generic_schema import GenericSchema
from infrahub.core.schema.node_schema import NodeSchema

from ..query import AttributeMigrationQuery, MigrationBaseQuery
from ..query.attribute_remove import AttributeRemoveQuery
from ..query.lineage_set_attribute import LineageSetKeyMigrationQuery, profile_and_template_kinds
from ..shared import AttributeSchemaMigration

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema import MainSchemaTypes
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

    from ..shared import MigrationInput


@dataclass(frozen=True)
class AttributeRemoveKinds:
    node_kinds: list[str]
    """The kinds whose nodes lose the attribute."""
    kinds_to_ignore: list[str]
    """The kinds that keep the attribute because they define it themselves."""


class NodeAttributeRemoveMigrationQuery01(AttributeMigrationQuery, AttributeRemoveQuery):
    name = "migration_node_attribute_remove_01"
    insert_return: bool = False

    def __init__(
        self,
        migration: AttributeSchemaMigration,
        new_schema_branch: SchemaBranch | None = None,
        **kwargs: Any,
    ) -> None:
        """Build the query that removes the attribute from the nodes of the kind and from their profiles and templates.

        Args:
            new_schema_branch: The schema of the branch after the change, read for the kinds that inherit from a generic.

        Raises:
            ValueError: When the kind is a generic with inheriting kinds and `new_schema_branch` is not given.

        """
        attribute_name = migration.previous_attribute_schema.name
        kinds = self._get_kinds(
            schema=migration.new_schema, attribute_name=attribute_name, new_schema_branch=new_schema_branch
        )
        super().__init__(
            migration=migration,
            attribute_name=attribute_name,
            node_kinds=kinds.node_kinds,
            kinds_to_ignore=kinds.kinds_to_ignore,
            **kwargs,
        )

    def _get_kinds(
        self, schema: MainSchemaTypes, attribute_name: str, new_schema_branch: SchemaBranch | None
    ) -> AttributeRemoveKinds:
        node_kinds = [schema.kind]
        kinds_to_ignore: list[str] = []
        if isinstance(schema, NodeSchema):
            node_kinds.extend([f"Profile{schema.kind}", f"Template{schema.kind}"])
        if isinstance(schema, GenericSchema) and schema.used_by:
            if new_schema_branch is None:
                raise ValueError(
                    f"The removal of {schema.kind}.{attribute_name} reads the kinds that inherit from {schema.kind},"
                    " and it is given no schema"
                )
            profile_kinds: list[str] = []
            template_kinds: list[str] = []
            for inheriting_kind in schema.used_by:
                inheriting_schema = new_schema_branch.get_node(name=inheriting_kind, duplicate=False)
                attribute = inheriting_schema.get_attribute_or_none(name=attribute_name)
                if attribute and not attribute.inherited:
                    kinds_to_ignore.extend((inheriting_kind, f"Template{inheriting_kind}"))
                else:
                    profile_kinds.append(f"Profile{inheriting_kind}")
                    template_kinds.append(f"Template{inheriting_kind}")
            node_kinds.extend([*profile_kinds, *template_kinds])
        return AttributeRemoveKinds(node_kinds=node_kinds, kinds_to_ignore=kinds_to_ignore)


class NodeAttributeRemoveMigrationQuery02(AttributeMigrationQuery, LineageSetKeyMigrationQuery):
    """Close the owners that profiles and object templates give to the attribute."""

    name = "migration_node_attribute_remove_02"

    def __init__(
        self, migration: AttributeSchemaMigration, new_schema_branch: SchemaBranch | None = None, **kwargs: Any
    ) -> None:
        super().__init__(
            migration=migration,
            node_kinds=[],
            set_key={"attribute": migration.previous_attribute_schema.name},
            **kwargs,
        )
        self.new_schema_branch = new_schema_branch

    async def query_init(self, db: InfrahubDatabase, **kwargs: Any) -> None:
        self.node_kinds, self.kinds_to_skip = profile_and_template_kinds(
            db=db,
            branch=self.branch,
            node_kind=self.migration.new_schema.kind,
            attribute_name=self.set_key["attribute"],
            schema_branch=self.new_schema_branch,
        )
        await super().query_init(db=db, **kwargs)


class NodeAttributeRemoveMigration(AttributeSchemaMigration):
    phase: ClassVar[MigrationPhase] = MigrationPhase.FIELD_REMOVE
    name: str = SCHEMA_UPDATE_NODE_ATTRIBUTE_REMOVE
    queries: Sequence[type[AttributeMigrationQuery]] = [
        NodeAttributeRemoveMigrationQuery01,
        NodeAttributeRemoveMigrationQuery02,
    ]

    async def build_query(
        self,
        migration_query: type[MigrationBaseQuery],
        migration_input: MigrationInput,
        branch: Branch,
    ) -> MigrationBaseQuery:
        return await migration_query.init(
            db=migration_input.db,
            branch=branch,
            at=migration_input.at,
            migration=self,
            user_id=migration_input.user_id,
            operation_ats=migration_input.operation_ats,
            node_ids=migration_input.node_ids,
            new_schema_branch=migration_input.new_schema_branch,
        )
