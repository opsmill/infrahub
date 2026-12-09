from __future__ import annotations

from collections.abc import Sequence  # noqa: TC003  needed for pydantic
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from infrahub.core.constants import GLOBAL_BRANCH_NAME, SCHEMA_UPDATE_NODE_RELATIONSHIP_REMOVE, RelationshipStatus
from infrahub.core.graph.schema import GraphRelationshipRelationships
from infrahub.core.migrations.schema.phases import MigrationPhase
from infrahub.core.query import QueryType
from infrahub.core.query.agnostic_field_closure import CLOSE_UNRETAINED_AGNOSTIC_FIELDS
from infrahub.core.query.vertex_metadata import stamp_vertex_metadata
from infrahub.core.schema.generic_schema import GenericSchema
from infrahub.core.schema.node_schema import NodeSchema
from infrahub.database import retry_db_transaction

from ..query import MigrationBaseQuery
from ..shared import MigrationResult, RelationshipSchemaMigration

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.path import SchemaPath
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

    from ..shared import MigrationInput


@dataclass(frozen=True)
class RelationshipRemoveQueryParams:
    """Everything the Cypher query needs, computed by the migration from the schema."""

    node_kinds: list[str]
    kinds_to_skip: list[str]
    rel_identifiers: list[str]


class RelationshipMigrationQuery(MigrationBaseQuery):
    type: QueryType = QueryType.WRITE

    def __init__(self, migration: RelationshipSchemaMigration, **kwargs: Any) -> None:
        self.migration = migration
        super().__init__(**kwargs)


class NodeRelationshipRemoveMigrationQuery(RelationshipMigrationQuery):
    """Close the graph data for a relationship, given a precomputed set of parameters.

    For every node of the given kinds, every ``Relationship`` vertex carrying one of the given
    identifiers is torn down: both ``IS_RELATED`` edges and the vertex's ``IS_PROTECTED`` /
    ``HAS_SOURCE`` / ``HAS_OWNER`` sub-edges. A vertex is skipped when either of its endpoint nodes is
    one of ``kinds_to_skip`` (a kind that still declares the identifier, e.g. a surviving inverse side
    or an inheriting kind that overrides the relationship). Because the data is only closed once no
    schema references the identifier, edge direction does not need to be considered.

    An active edge created on the branch the migration runs on is closed in place (its ``to`` time is
    set); an active edge inherited from a parent/global branch is left intact and shadowed by a new
    ``deleted`` edge on the migration branch. A branch-agnostic relationship therefore keeps its global
    edges open, and those are closed at the end of the same statement once the removal has left no
    branch able to read both of its peers.
    """

    name = "migration_node_relationship_remove"
    insert_return: bool = False
    deleted_item = "rel"

    def __init__(self, query_params: RelationshipRemoveQueryParams, **kwargs: Any) -> None:
        self.query_params = query_params
        super().__init__(**kwargs)

    def render_selection(self) -> str:
        branch_filter, _ = self.branch.get_query_filter_path(at=self.at.to_string())
        return """
        // ----------------------------------------------------------
        // Find all active nodes of the kind the relationship was removed from
        // ----------------------------------------------------------
        %(node_match)s
        CALL (node) {
            MATCH (root:Root)<-[r:IS_PART_OF]-(node)
            WHERE %(branch_filter)s
            RETURN r AS root_edge
            ORDER BY r.branch_level DESC, r.from DESC
            LIMIT 1
        }
        WITH node AS active_node, root_edge
        WHERE root_edge.status = "active"

        // ----------------------------------------------------------
        // Find the Relationship vertices of the removed identifier connected to the node
        // ----------------------------------------------------------
        MATCH (active_node)-[:IS_RELATED]-(rel:Relationship)
        WHERE rel.name IN $rel_identifiers
        WITH DISTINCT active_node, rel

        // The relationship must be currently active for this node on the branch
        CALL (active_node, rel) {
            MATCH (active_node)-[r:IS_RELATED]-(rel)
            WHERE %(branch_filter)s
            RETURN r AS near_edge
            ORDER BY r.branch_level DESC, r.from DESC, r.status ASC
            LIMIT 1
        }
        WITH active_node, rel, near_edge
        WHERE near_edge.status = "active"

        // Resolve the peer on the far side (a distinct node) from its active edge, and skip the vertex
        // when the peer's kind still declares the identifier
        CALL (active_node, rel) {
            MATCH (rel)-[r:IS_RELATED]-(far_peer)
            WHERE far_peer <> active_node AND %(branch_filter)s
            RETURN far_peer, r AS far_edge
            ORDER BY r.branch_level DESC, r.from DESC, r.status ASC
            LIMIT 1
        }
        WITH active_node, rel, far_peer, far_edge
        WHERE far_edge.status = "active"
          AND none(label IN labels(far_peer) WHERE label IN $kinds_to_skip)
        """ % {
            "node_match": self.render_node_match(
                "node",
                self.query_params.node_kinds,
                conditions=["none(label IN labels(node) WHERE label IN $kinds_to_skip)"],
            ),
            "branch_filter": branch_filter,
        }

    async def query_init(self, db: InfrahubDatabase, **kwargs: Any) -> None:  # noqa: ARG002
        params = self.query_params

        branch_filter, branch_params = self.branch.get_query_filter_path(at=self.at.to_string())
        self.params.update(branch_params)
        self.params["kinds_to_skip"] = params.kinds_to_skip
        self.params["rel_identifiers"] = params.rel_identifiers
        self.params["at"] = self.at.to_string()
        self.params["branch_name"] = self.branch.name
        self.params["global_branch_name"] = GLOBAL_BRANCH_NAME
        self.params["user_id"] = self.user_id
        self.params["set_metadata"] = self.branch.is_default or self.branch.is_global
        self.params["rel_prop"] = {
            "branch": self.branch.name,
            "branch_level": self.branch.hierarchy_level,
            "status": RelationshipStatus.DELETED.value,
            "from": self.at.to_string(),
            "from_user_id": self.user_id,
        }

        query_template = """
        %(selection)s

        // ----------------------------------------------------------
        // Update metadata on the Relationship vertex and node on default/global branch
        // ----------------------------------------------------------
        CALL (active_node, rel) {
            WITH active_node, rel
            WHERE $set_metadata
            %(stamp_rel)s
            %(stamp_active_node)s
        }

        // ----------------------------------------------------------
        // Close every edge of the Relationship vertex (both IS_RELATED edges and the sub-edges)
        // ----------------------------------------------------------
        WITH DISTINCT rel
        MATCH (rel)-[edge]-(peer)
        WITH DISTINCT rel, type(edge) AS edge_type, peer
        CALL (rel, edge_type, peer) {
            MATCH (rel)-[r%(dynamic_edge_type)s]-(peer)
            WHERE %(edge_type_filter)s %(branch_filter)s
            RETURN r AS active_edge
            ORDER BY r.branch_level DESC, r.from DESC, r.status ASC
            LIMIT 1
        }
        WITH rel, peer, active_edge, startNode(active_edge) AS edge_start, endNode(active_edge) AS edge_end
        WHERE active_edge.status = "active"

        // ----------------------------------------------------------
        // Inherited edge (parent/global branch): shadow it with a deleted edge on the migration branch
        // ----------------------------------------------------------
        CALL (edge_start, edge_end, active_edge) {
            WITH edge_start, edge_end, active_edge
            WHERE active_edge.branch <> $branch_name
            %(create_deleted_edge)s
        }
        // ----------------------------------------------------------
        // Edge created on this branch: close it in place
        // ----------------------------------------------------------
        CALL (active_edge) {
            WITH active_edge
            WHERE active_edge.branch = $branch_name AND active_edge.to IS NULL
            SET active_edge.to = $at, active_edge.to_user_id = $user_id
        }
        // ----------------------------------------------------------
        // Update metadata on the peer node on default/global branch
        // ----------------------------------------------------------
        CALL (peer) {
            WITH peer
            WHERE $set_metadata AND peer:Node
            %(stamp_peer)s
        }

        // ----------------------------------------------------------
        // Clean up branch-agnostic edges when they become unreachable
        // ----------------------------------------------------------
        WITH collect(DISTINCT rel) AS agnostic_candidates
        %(close_unretained_agnostic_fields)s
        UNWIND agnostic_candidates AS rel
        RETURN DISTINCT rel
        """
        stamp_rel, stamp_params = stamp_vertex_metadata("rel", at=self.at, operation_ats=self.operation_ats)
        self.params.update(stamp_params)
        stamp_active_node, stamp_params = stamp_vertex_metadata(
            "active_node", at=self.at, operation_ats=self.operation_ats
        )
        self.params.update(stamp_params)
        stamp_peer, stamp_params = stamp_vertex_metadata("peer", at=self.at, operation_ats=self.operation_ats)
        self.params.update(stamp_params)
        query = query_template % {
            "branch_filter": branch_filter,
            "selection": self.render_selection(),
            "close_unretained_agnostic_fields": CLOSE_UNRETAINED_AGNOSTIC_FIELDS,
            "stamp_rel": stamp_rel,
            "stamp_active_node": stamp_active_node,
            "stamp_peer": stamp_peer,
            "dynamic_edge_type": db.dialect.relationship_type("edge_type"),
            "edge_type_filter": db.dialect.relationship_type_filter(variable="r", expression="edge_type"),
            "create_deleted_edge": db.dialect.create_typed_edge(
                start="edge_start",
                end="edge_end",
                expression="type(active_edge)",
                edge_types=list(GraphRelationshipRelationships.model_fields),
                updates="SET new_edge = $rel_prop, new_edge.hierarchy = active_edge.hierarchy",
            ),
        }
        self.add_to_query(query)


class NodeRelationshipRemoveMigration(RelationshipSchemaMigration):
    phase: ClassVar[MigrationPhase] = MigrationPhase.FIELD_REMOVE
    name: str = SCHEMA_UPDATE_NODE_RELATIONSHIP_REMOVE
    queries: Sequence[type[RelationshipMigrationQuery]] = [NodeRelationshipRemoveMigrationQuery]

    @classmethod
    def get_changed_kinds(
        cls, schema_path: SchemaPath, previous_schema: SchemaBranch, new_schema: SchemaBranch
    ) -> frozenset[str]:
        """Add the kinds of the peer, because both sides of a relationship share its Relationship vertices."""
        changed_kinds = super().get_changed_kinds(
            schema_path=schema_path, previous_schema=previous_schema, new_schema=new_schema
        )
        previous_node_schema = cls.get_previous_node_schema(
            schema_path=schema_path, previous_schema=previous_schema, new_schema=new_schema
        )
        if not schema_path.field_name or previous_node_schema is None:
            return changed_kinds
        relationship = previous_node_schema.get_relationship_or_none(name=schema_path.field_name)
        if relationship is None:
            return changed_kinds
        return (
            changed_kinds
            | previous_schema.get_dependent_kinds(name=relationship.peer)
            | new_schema.get_dependent_kinds(name=relationship.peer)
        )

    def _build_query_params(self, new_schema_branch: SchemaBranch) -> RelationshipRemoveQueryParams | None:
        """Analyse the schema of the branch after the change and return the query parameters, or None if there is nothing to close.

        The data of a relationship is shared by both of its schema sides (an outbound relationship and
        its inbound inverse share the same identifier and the same ``Relationship`` vertices). It is
        only closed once no schema still uses the identifier for the affected peers. When the node's own
        kind or the peer kind still declares the identifier, every vertex would be skipped, so the
        migration short-circuits and runs no query.
        """
        previous_relationship = self.previous_relationship_schema
        # The kind rename runs in an earlier phase, so the nodes already carry the new kind
        node_kind = self.new_schema.kind
        identifier = previous_relationship.get_identifier()

        # Kinds that still declare the identifier in the (post-update) schema keep the relationship data
        # alive (a surviving inverse side, or an inheriting kind that overrides and keeps it), so their
        # vertices must be skipped.
        kinds_to_skip: set[str] = set()
        for other_schema in new_schema_branch.get_all(duplicate=False).values():
            if not isinstance(other_schema, (NodeSchema, GenericSchema)):
                continue
            if not any(rel.identifier == identifier for rel in other_schema.relationships):
                continue
            still_declaring = [other_schema.kind]
            if isinstance(other_schema, GenericSchema):
                still_declaring.extend(other_schema.used_by)
            for kind in still_declaring:
                kinds_to_skip.update([kind, f"Profile{kind}", f"Template{kind}"])

        # If the node itself or its peer still declares the identifier, no vertex would be closed.
        if node_kind in kinds_to_skip or previous_relationship.peer in kinds_to_skip:
            return None

        # Expand the population to the profile and object-template copies of the kind, and for a generic
        # to the profile/template copies of the kinds that inherit it.
        node_kinds: list[str] = [node_kind, f"Profile{node_kind}", f"Template{node_kind}"]
        if isinstance(self.new_schema, GenericSchema):
            for inheriting_kind in self.new_schema.used_by:
                node_kinds.extend([f"Profile{inheriting_kind}", f"Template{inheriting_kind}"])

        # Profiles and object templates replicate the relationship under "profile_"/"template_"-prefixed
        # identifiers, and the schema diff never emits a migration for those kinds, so all three close.
        rel_identifiers = [identifier, f"profile_{identifier}", f"template_{identifier}"]

        return RelationshipRemoveQueryParams(
            node_kinds=node_kinds,
            kinds_to_skip=sorted(kinds_to_skip),
            rel_identifiers=rel_identifiers,
        )

    async def _build_query(
        self, migration_input: MigrationInput, branch: Branch, db: InfrahubDatabase
    ) -> NodeRelationshipRemoveMigrationQuery | None:
        """Return the query that closes the relationship, built on `db`, or None when there is nothing to close."""
        query_params = self._build_query_params(new_schema_branch=migration_input.get_new_schema_branch())
        if query_params is None:
            return None
        return await NodeRelationshipRemoveMigrationQuery.init(
            db=db,
            branch=branch,
            at=migration_input.at,
            migration=self,
            user_id=migration_input.user_id,
            operation_ats=migration_input.operation_ats,
            query_params=query_params,
            node_ids=migration_input.node_ids,
        )

    async def build_queries(self, migration_input: MigrationInput, branch: Branch) -> list[MigrationBaseQuery]:
        """Build the query that closes the relationship, or none when a kind that still declares it keeps its data."""
        query = await self._build_query(migration_input=migration_input, branch=branch, db=migration_input.db)
        return [] if query is None else [query]

    @retry_db_transaction(name="relationship_remove_schema_migration")
    async def execute(
        self,
        migration_input: MigrationInput,
        branch: Branch,
        queries: Sequence[type[MigrationBaseQuery]] | None = None,  # noqa: ARG002
    ) -> MigrationResult:
        result = MigrationResult()

        async with migration_input.db.start_transaction() as ts:
            query = await self._build_query(migration_input=migration_input, branch=branch, db=ts)
            if query is None:
                return result
            await query.execute(db=ts)
            result.nbr_migrations_executed += query.get_nbr_migrations_executed()

        return result
