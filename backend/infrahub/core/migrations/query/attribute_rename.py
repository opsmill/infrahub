from __future__ import annotations

from typing import TYPE_CHECKING, Any

from pydantic import BaseModel

from infrahub.core.constants import GLOBAL_BRANCH_NAME, BranchSupportType, RelationshipStatus
from infrahub.core.constants.database import DatabaseEdgeType
from infrahub.core.graph.schema import GraphAttributeRelationships
from infrahub.core.migrations.query.selection import MigrationSelectionQuery
from infrahub.core.query.agnostic_field_closure import CLOSE_UNRETAINED_AGNOSTIC_FIELDS
from infrahub.core.query.vertex_metadata import stamp_vertex_metadata

if TYPE_CHECKING:
    from infrahub.database import InfrahubDatabase

SINGLE_PEER_EDGE_TYPES = (DatabaseEdgeType.HAS_VALUE, DatabaseEdgeType.IS_PROTECTED)
"""The types of the edges that an attribute holds to one peer at a time on a branch."""


class AttributeInfo(BaseModel):
    name: str
    node_kind: str
    branch_support: str = BranchSupportType.AWARE.value


class AttributeRenameQuery(MigrationSelectionQuery):
    name = "attribute_rename"
    insert_return: bool = False

    def __init__(
        self,
        previous_attr: AttributeInfo,
        new_attr: AttributeInfo,
        **kwargs: Any,
    ) -> None:
        self.previous_attr = previous_attr
        self.new_attr = new_attr
        super().__init__(**kwargs)

    def render_match(self) -> str:
        """Select the nodes to rename the attribute on. Subclasses narrow this to add their own guards."""
        kind = self.previous_attr.node_kind
        return """
        // --------------
        // Find all possible nodes
        // --------------
        %(node_match)s
        """ % {
            "node_match": self.render_node_match(
                "node",
                [kind, f"Profile{kind}", f"Template{kind}"],
                conditions=["exists((node)-[:HAS_ATTRIBUTE]-(:Attribute { name: $prev_attr.name }))"],
            )
        }

    def render_selection(self) -> str:
        branch_filter, _ = self.branch.get_query_filter_path(at=self.at.to_string())
        return (
            self.render_match()
            + """
        // --------------
        // Filter to just the active nodes
        // --------------
        CALL (node) {
            MATCH (root:Root)<-[r:IS_PART_OF]-(node)
            WHERE %(branch_filter)s
            RETURN r
            ORDER BY r.branch_level DESC, r.from DESC, r.status ASC
            LIMIT 1
        }
        WITH node as active_node
        WHERE r.status = "active"
        // --------------
        // Find all the attributes that need to be updated
        // --------------
        CALL (active_node) {
            MATCH (active_node)-[r:HAS_ATTRIBUTE]-(active_attr:Attribute { name: $prev_attr.name })
            WHERE %(branch_filter)s
            RETURN r, active_attr
            ORDER BY r.branch_level DESC, r.from DESC, r.status ASC
            LIMIT 1
        }
        WITH active_node, active_attr
        WHERE r.status = "active"
        """
            % {"branch_filter": branch_filter}
        )

    def _render_edges_to_move(self, branch_filter: str) -> str:
        """Return the Cypher that keeps one row per active edge of the old attribute, with `is_copied` on the edges to copy."""
        return """
        // --------------
        // Keep the latest edge of each type between the old attribute and each of its peers
        // --------------
        MATCH (active_attr)-[r]-(peer_node)
        WHERE %(branch_filter)s
        WITH active_node, active_attr, new_attr, type(r) AS edge_type, peer_node, r
        ORDER BY r.branch_level DESC, r.from DESC, r.status ASC
        WITH active_node, active_attr, new_attr, edge_type, peer_node, head(collect(r)) AS r
        ORDER BY r.branch_level DESC, r.from DESC, r.status ASC
        WITH active_node, active_attr, new_attr, edge_type, collect(r) AS latest_edges
        // --------------
        // A branch that changes the value or the protected flag writes no deleted edge over the inherited one,
        // so of these two types only the latest edge across all the peers is copied
        // --------------
        UNWIND latest_edges AS r
        WITH active_node, active_attr, new_attr, edge_type, r,
            r = head(latest_edges) OR NOT edge_type IN $single_peer_edge_types AS is_copied
        WHERE r.status = "active"
        """ % {"branch_filter": branch_filter}

    def _render_edge_copy(self, db: InfrahubDatabase) -> str:
        return """
        // --------------
        // Copy the edges of the old attribute onto the new one, preserving their direction
        // --------------
        WITH active_node, active_attr, new_attr, edge_type, r, is_copied, startNode(r) AS source, endNode(r) AS target
        WITH active_node, active_attr, new_attr, edge_type, r, is_copied, source, target,
            CASE source WHEN active_attr THEN new_attr ELSE source END AS copy_source,
            CASE target WHEN active_attr THEN new_attr ELSE target END AS copy_target
        FOREACH (_ IN CASE WHEN is_copied AND edge_type <> "IS_RESERVED" THEN [1] ELSE [] END |
            %(create_copy)s
        )
        // IS_RESERVED edges keep every property of the record, including its -global- branch
        FOREACH (_ IN CASE WHEN is_copied AND edge_type = "IS_RESERVED" THEN [1] ELSE [] END |
            CREATE (copy_source)-[new_edge:IS_RESERVED]->(copy_target)
            // start with the properties of the original edge to be sure none are lost
            SET new_edge = properties(r)
            // set the new properties for the fresh edge
            SET new_edge += $rel_props_create
            // make sure the branch and branch level stay the same as the original
            SET new_edge.branch = r.branch, new_edge.branch_level = r.branch_level
            // make sure that the new edge is open
            REMOVE new_edge.to, new_edge.to_user_id
        )
        """ % {
            "create_copy": db.dialect.create_typed_edge(
                start="copy_source",
                end="copy_target",
                expression="edge_type",
                edge_types=list(GraphAttributeRelationships.model_fields),
                updates="SET new_edge = $rel_props_create",
            )
        }

    def _render_old_edge_end(self, db: InfrahubDatabase) -> str:
        return """
        // --------------
        // An edge owned by another branch cannot be modified from here, so on a branch other than the
        // default one the old attribute is ended by shadowing it with a deleted edge. IS_RESERVED
        // edges remain global.
        // --------------
        FOREACH (_ IN CASE
            WHEN $shadow_other_branch_edges AND r.branch <> $branch_name AND edge_type <> "IS_RESERVED" THEN [1]
            ELSE []
        END |
            %(create_deleted_edge)s
        )
        // --------------
        // The edges this branch owns are closed
        // --------------
        FOREACH (_ IN CASE WHEN r.branch = $branch_name THEN [1] ELSE [] END |
            SET r.to = $current_time, r.to_user_id = $user_id
        )
        """ % {
            "create_deleted_edge": db.dialect.create_typed_edge(
                start="source",
                end="target",
                expression="edge_type",
                edge_types=list(GraphAttributeRelationships.model_fields),
                updates="SET new_edge = $rel_props_delete",
            )
        }

    async def query_init(self, db: InfrahubDatabase, **kwargs: Any) -> None:  # noqa: ARG002
        branch_filter, branch_params = self.branch.get_query_filter_path(at=self.at.to_string())
        self.params.update(branch_params)

        self.params["new_attr"] = self.new_attr.model_dump()
        self.params["prev_attr"] = self.previous_attr.model_dump()

        self.params["single_peer_edge_types"] = [edge_type.value for edge_type in SINGLE_PEER_EDGE_TYPES]

        self.params["current_time"] = self.at.to_string()
        self.params["branch_name"] = self.branch.name

        self.params["user_id"] = self.user_id

        self.params["rel_props_create"] = {
            "branch": self.branch.name,
            "branch_level": self.branch.hierarchy_level,
            "status": RelationshipStatus.ACTIVE.value,
            "from": self.at.to_string(),
            "from_user_id": self.user_id,
        }

        self.params["rel_props_delete"] = {
            "branch": self.branch.name,
            "branch_level": self.branch.hierarchy_level,
            "status": RelationshipStatus.DELETED.value,
            "from": self.at.to_string(),
            "from_user_id": self.user_id,
        }

        # Set metadata for vertex properties on default/global branch
        self.params["set_metadata"] = self.branch.is_default or self.branch.is_global
        # Elsewhere, edges owned by another branch are shadowed rather than closed
        self.params["shadow_other_branch_edges"] = not (self.branch.is_default or self.branch.is_global)

        # Read by the closure of the old attribute vertices' global edges
        self.params["global_branch_name"] = GLOBAL_BRANCH_NAME
        self.params["at"] = self.at.to_string()

        self.add_to_query(self.render_selection())

        add_uuid = db.render_uuid_generation(node_label="new_attr", node_attr="uuid")
        query = """
        // --------------
        // Create the new attribute vertexes
        // --------------
        CREATE (new_attr:Attribute { name: $new_attr.name, branch_support: $new_attr.branch_support })
        %(add_uuid)s
        WITH active_node, active_attr, new_attr
        """ % {"add_uuid": add_uuid}
        self.add_to_query(query)
        self.add_to_query(self._render_edges_to_move(branch_filter=branch_filter))
        self.add_to_query(self._render_edge_copy(db=db))
        self.add_to_query(self._render_old_edge_end(db=db))

        stamp_node, stamp_params = stamp_vertex_metadata(
            "active_node", at=self.at, operation_ats=self.operation_ats, at_param="current_time"
        )
        self.params.update(stamp_params)
        query = """
        WITH DISTINCT active_attr, new_attr, active_node
        // --------------
        // Set metadata on new Attribute and Node vertices if on default/global branch
        // --------------
        CALL (new_attr, active_node) {
            WITH new_attr, active_node
            WHERE $set_metadata
            // The renamed Attribute vertex is created here, so it has no prior metadata to snapshot
            SET new_attr.created_at = $current_time, new_attr.created_by = $user_id
            SET new_attr.updated_at = $current_time, new_attr.updated_by = $user_id
            %(stamp_node)s
        }
        // --------------
        // Retire the global edges linked to the old Attribute vertex if it is no longer reachable
        // on any branch.
        // --------------
        WITH collect(active_attr) AS agnostic_candidates, count(new_attr) AS nbr_new_attributes
        %(close_unretained_agnostic_fields)s
        RETURN nbr_new_attributes
        """ % {
            "close_unretained_agnostic_fields": CLOSE_UNRETAINED_AGNOSTIC_FIELDS,
            "stamp_node": stamp_node,
        }
        self.add_to_query(query)
