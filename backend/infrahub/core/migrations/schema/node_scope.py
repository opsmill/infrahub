from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, assert_never

from pydantic import BaseModel, ConfigDict, field_serializer, field_validator

from infrahub.core.constants import SCHEMA_UPDATE_NODE_RELATIONSHIP_REMOVE, BranchSupportType, SchemaPathType
from infrahub.core.diff.model.path import BranchTrackingId
from infrahub.core.migrations.shared import SchemaMigration
from infrahub.core.query import Query, QueryType
from infrahub.core.schema.constants import INTERNAL_SCHEMA_NODE_KINDS
from infrahub.core.timestamp import Timestamp

if TYPE_CHECKING:
    from collections.abc import Generator, Sequence

    from infrahub.core.diff.repository.repository import DiffRepository
    from infrahub.core.migrations.schema.models import SchemaApplyMigrationData
    from infrahub.core.models import SchemaUpdateMigrationInfo
    from infrahub.core.path import SchemaPath
    from infrahub.core.schema import MainSchemaTypes
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase


class CreatedNodesScope(BaseModel):
    """The nodes created on one of `branches` from `created_from`, included, to `created_to`, excluded."""

    model_config = ConfigDict(arbitrary_types_allowed=True, extra="forbid")

    branches: list[str]
    created_from: Timestamp
    created_to: Timestamp

    @field_serializer("created_from", "created_to")
    def serialize_timestamp(self, value: Timestamp) -> str:
        return value.to_string()

    @field_validator("created_from", "created_to", mode="before")
    @classmethod
    def validate_timestamp(cls, value: Any) -> Timestamp:
        return Timestamp(value)


class BranchDiffNodesScope(BaseModel):
    """The nodes that the diff of `diff_branch` against the default branch lists as changed, without the schema nodes."""

    model_config = ConfigDict(extra="forbid")

    diff_branch: str


MigrationNodeScope = CreatedNodesScope | BranchDiffNodesScope


@dataclass(frozen=True)
class CreatedNodeUuidsQueryResult:
    uuid: str


class CreatedNodeUuidsQuery(Query):
    """Get the UUID of each node whose first `IS_PART_OF` edge on one of the branches starts inside the window.

    A closed edge counts, so a node deleted inside the window is returned, and a node whose vertex was replaced
    inside the window is left out when the edge of its earlier vertex starts before the window.
    """

    name = "migration-created-node-uuids"
    type = QueryType.READ
    insert_return = False

    def __init__(self, branches: Sequence[str], created_from: Timestamp, created_to: Timestamp, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.params = {
            "branches": list(branches),
            "created_from": created_from.to_string(),
            "created_to": created_to.to_string(),
        }
        query = """
UNWIND $branches AS branch_name
CALL (branch_name) {
    MATCH (node)-[r:IS_PART_OF]->()
    USING INDEX SEEK r:IS_PART_OF(from)
    WHERE r.from >= $created_from AND r.from < $created_to
    AND r.branch = branch_name
    WITH DISTINCT node.uuid AS uuid
    WHERE NOT EXISTS {
        MATCH (:Node {uuid: uuid})-[earlier:IS_PART_OF]->()
        WHERE earlier.branch = branch_name AND earlier.from < $created_from
    }
    RETURN uuid
}
RETURN DISTINCT uuid
ORDER BY uuid
        """
        self.add_to_query(query=query)
        self.return_labels = ["uuid"]

    def get_data(self) -> Generator[CreatedNodeUuidsQueryResult]:
        for result in self.get_results():
            yield CreatedNodeUuidsQueryResult(uuid=result.get_as_type("uuid", str))


class MigrationNodeScopeResolver:
    """Resolve a node scope to the UUIDs of its nodes."""

    def __init__(self, db: InfrahubDatabase, diff_repository: DiffRepository) -> None:
        self.db = db
        self.diff_repository = diff_repository

    async def resolve(self, *, scope: MigrationNodeScope) -> list[str]:
        """Return the UUID of each node of the scope once, in the order of the UUIDs."""
        match scope:
            case CreatedNodesScope():
                return await self._resolve_created_nodes(scope=scope)
            case BranchDiffNodesScope():
                return await self._resolve_branch_diff_nodes(scope=scope)
            case _:
                assert_never(scope)

    async def _resolve_created_nodes(self, scope: CreatedNodesScope) -> list[str]:
        query = CreatedNodeUuidsQuery(
            branches=scope.branches, created_from=scope.created_from, created_to=scope.created_to
        )
        await query.execute(db=self.db)
        return [result.uuid for result in query.get_data()]

    async def _resolve_branch_diff_nodes(self, scope: BranchDiffNodesScope) -> list[str]:
        tracking_id = BranchTrackingId(name=scope.diff_branch)
        changed_node_uuids = await self.diff_repository.get_affected_node_uuids(
            diff_branch_name=scope.diff_branch, tracking_id=tracking_id, exclude_kinds=INTERNAL_SCHEMA_NODE_KINDS
        )
        return sorted(changed_node_uuids)


UNMERGED_BRANCH_SUPPORT = frozenset({BranchSupportType.LOCAL, BranchSupportType.AGNOSTIC})
"""The branch support of data that the graph merge does not copy to the default branch."""


class MigrationScopeSelector:
    """Choose whether a migration of a schema application runs on the nodes of its scope or on every node."""

    def scope_for(
        self, *, migration: SchemaUpdateMigrationInfo, data: SchemaApplyMigrationData, node_ids: list[str]
    ) -> list[str] | None:
        """Return the nodes that the migration runs on, or `None` for every node.

        When the scope is a window of created nodes, a migration of branch-local or branch-agnostic data runs on every
        node, because no merge copies that data to the nodes that existed before the window. A relationship removal
        runs on every node too, because a node that existed before the window can have gained a peer inside it.
        """
        match data.node_scope:
            case None:
                return None
            case BranchDiffNodesScope():
                return node_ids
            case CreatedNodesScope():
                if migration.migration_name == SCHEMA_UPDATE_NODE_RELATIONSHIP_REMOVE or self._writes_unmerged_data(
                    path=migration.path, previous_schema=data.previous_schema, new_schema=data.new_schema
                ):
                    return None
                return node_ids
            case _:
                assert_never(data.node_scope)

    def _writes_unmerged_data(self, path: SchemaPath, previous_schema: SchemaBranch, new_schema: SchemaBranch) -> bool:
        """Return whether the migration writes branch-local or branch-agnostic data, which no merge copies.

        The branch support is read from the new schema, and from the previous one for what the new one no longer holds.
        """
        new_node_schema = (
            new_schema.get(name=path.schema_kind, duplicate=False) if new_schema.has(name=path.schema_kind) else None
        )
        previous_node_schema = SchemaMigration.get_previous_node_schema(
            schema_path=path, previous_schema=previous_schema, new_schema=new_schema
        )
        node_schemas = [schema for schema in (new_node_schema, previous_node_schema) if schema is not None]
        if not node_schemas:
            return False
        if node_schemas[0].branch in UNMERGED_BRANCH_SUPPORT:
            return True
        if not path.field_name:
            return False
        for node_schema in node_schemas:
            field_branch = self._get_field_branch(
                node_schema=node_schema, path_type=path.path_type, field_name=path.field_name
            )
            if field_branch is not None:
                return field_branch in UNMERGED_BRANCH_SUPPORT
        return False

    def _get_field_branch(
        self, node_schema: MainSchemaTypes, path_type: SchemaPathType, field_name: str
    ) -> BranchSupportType | None:
        match path_type:
            case SchemaPathType.ATTRIBUTE:
                attribute = node_schema.get_attribute_or_none(name=field_name)
                return attribute.branch if attribute is not None else None
            case SchemaPathType.RELATIONSHIP:
                relationship = node_schema.get_relationship_or_none(name=field_name)
                return relationship.branch if relationship is not None else None
            case _:
                return None
