from __future__ import annotations

from typing import TYPE_CHECKING, Any

from pydantic import BaseModel

from infrahub.core.constants import GLOBAL_BRANCH_NAME, BranchSupportType, RelationshipStatus
from infrahub.core.constants.database import DatabaseEdgeType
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
        MATCH (active_attr)-[edge]-()
        WITH DISTINCT active_node, active_attr, new_attr, type(edge) AS edge_type
        // A branch that changes the value or the protected flag writes no deleted edge for the inherited one,
        // so only the latest edge across all the peers tells which one the attribute holds
        CALL (active_attr, edge_type) {
            MATCH (active_attr)-[r]-(peer_node)
            WHERE type(r) = edge_type AND %(branch_filter)s
            WITH peer_node, r
            ORDER BY r.branch_level DESC, r.from DESC, r.status ASC
            WITH peer_node, head(collect(r)) AS r
            ORDER BY r.branch_level DESC, r.from DESC, r.status ASC
            WITH collect(peer_node) AS peer_nodes, collect(r) AS latest_edges
            UNWIND range(0, size(latest_edges) - 1) AS position
            RETURN peer_nodes[position] AS peer_node, latest_edges[position] AS r,
                position = 0 OR NOT edge_type IN $single_peer_edge_types AS is_copied
        }
        WITH active_node, active_attr, r, peer_node, new_attr, is_copied
        WHERE r.status = "active"
        // --------------
        // Copy the edges of the old attribute onto the new one, preserving their direction
        // --------------
        CALL (peer_node, r, new_attr, is_copied) {
            WITH peer_node, r, new_attr, is_copied
            WHERE is_copied AND startNode(r) = peer_node
            CREATE (new_attr)<-[new_edge:$(type(r)) $rel_props_create ]-(peer_node)
            // IS_RESERVED edges keep every property of the record, including its -global- branch
            WITH new_edge, r
            WHERE type(r) = "IS_RESERVED"
            // start with the properties of the original edge to be sure none are lost
            SET new_edge = properties(r)
            // set the new properties for the fresh edge
            SET new_edge += $rel_props_create
            // make sure the branch and branch level stay the same as the original
            SET new_edge.branch = r.branch, new_edge.branch_level = r.branch_level
            // make sure that the new edge is open
            REMOVE new_edge.to, new_edge.to_user_id
        }
        CALL (peer_node, r, new_attr, is_copied) {
            WITH peer_node, r, new_attr, is_copied
            WHERE is_copied AND endNode(r) = peer_node
            CREATE (new_attr)-[new_edge:$(type(r)) $rel_props_create ]->(peer_node)
            // IS_RESERVED edges keep every property of the record, including its -global- branch
            WITH new_edge, r
            WHERE type(r) = "IS_RESERVED"
            // start with the properties of the original edge to be sure none are lost
            SET new_edge = properties(r)
            // set the new properties for the fresh edge
            SET new_edge += $rel_props_create
            // make sure the branch and branch level stay the same as the original
            SET new_edge.branch = r.branch, new_edge.branch_level = r.branch_level
            // make sure that the new edge is open
            REMOVE new_edge.to, new_edge.to_user_id
        }
        """ % {"branch_filter": branch_filter, "add_uuid": add_uuid}
        self.add_to_query(query)

        stamp_node, stamp_params = stamp_vertex_metadata(
            "active_node", at=self.at, operation_ats=self.operation_ats, at_param="current_time"
        )
        self.params.update(stamp_params)
        query = """
        // --------------
        // An edge owned by another branch cannot be modified from here, so on a branch other than the
        // default one the old attribute is ended by shadowing it with a deleted edge. IS_RESERVED
        // edges remain global.
        // --------------
        CALL (peer_node, r, active_attr) {
            WITH peer_node, r, active_attr
            WHERE $shadow_other_branch_edges
              AND r.branch <> $branch_name
              AND NOT type(r) = "IS_RESERVED"
              AND startNode(r) = peer_node
            CREATE (active_attr)<-[:$(type(r)) $rel_props_delete ]-(peer_node)
        }
        CALL (peer_node, r, active_attr) {
            WITH peer_node, r, active_attr
            WHERE $shadow_other_branch_edges
              AND r.branch <> $branch_name
              AND NOT type(r) = "IS_RESERVED"
              AND endNode(r) = peer_node
            CREATE (active_attr)-[:$(type(r)) $rel_props_delete ]->(peer_node)
        }
        // --------------
        // The edges this branch owns are closed
        // --------------
        CALL (r) {
            WITH r
            WHERE r.branch = $branch_name
            SET r.to = $current_time, r.to_user_id = $user_id
        }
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
