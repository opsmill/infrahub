from __future__ import annotations

from typing import TYPE_CHECKING, Any

from infrahub.core.constants import GLOBAL_BRANCH_NAME, RelationshipStatus
from infrahub.core.graph.schema import GraphAttributeRelationships
from infrahub.core.migrations.query.selection import MigrationSelectionQuery
from infrahub.core.query.agnostic_field_closure import CLOSE_UNRETAINED_AGNOSTIC_FIELDS
from infrahub.core.query.vertex_metadata import stamp_vertex_metadata

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.database import InfrahubDatabase


class AttributeRemoveQuery(MigrationSelectionQuery):
    name = "attribute_remove"
    insert_return: bool = False
    deleted_item = "active_attr"

    def __init__(
        self,
        attribute_name: str,
        node_kinds: list[str],
        kinds_to_ignore: Sequence[str] = (),
        **kwargs: Any,
    ) -> None:
        self.attribute_name = attribute_name
        self.node_kinds = node_kinds
        self.kinds_to_ignore = list(kinds_to_ignore)
        super().__init__(**kwargs)

    def render_selection(self) -> str:
        branch_filter, _ = self.branch.get_query_filter_path(at=self.at.to_string())
        return """
        // ------------
        // Find all the active nodes
        // ------------
        %(node_match)s
        CALL (node) {
            MATCH (root:Root)<-[r:IS_PART_OF]-(node)
            WHERE %(branch_filter)s
            RETURN node as n1, r as r1
            ORDER BY r.branch_level DESC, r.from DESC
            LIMIT 1
        }
        WITH n1 as active_node, r1 as rb
        WHERE rb.status = "active"
        // ------------
        // Find all the attributes that need to be updated
        // ------------
        CALL (active_node) {
            MATCH (active_node)-[r:HAS_ATTRIBUTE]-(attr:Attribute { name: $attr_name })
            WHERE %(branch_filter)s
            RETURN active_node as n1, r as r1, attr as attr1
            ORDER BY r.branch_level DESC, r.from DESC
            LIMIT 1
        }
        WITH n1 as active_node, r1 as rb, attr1 as active_attr
        WHERE rb.status = "active"
        """ % {
            "node_match": self.render_node_match(
                "node",
                self.node_kinds,
                conditions=[
                    "size($kinds_to_ignore) = 0 OR NOT any(l IN labels(node) WHERE l IN $kinds_to_ignore)",
                    "exists((node)-[:HAS_ATTRIBUTE]-(:Attribute { name: $attr_name }))",
                ],
            ),
            "branch_filter": branch_filter,
        }

    async def query_init(self, db: InfrahubDatabase, **kwargs: Any) -> None:  # noqa: ARG002
        branch_filter, branch_params = self.branch.get_query_filter_path(at=self.at.to_string())
        self.params.update(branch_params)

        self.params["kinds_to_ignore"] = self.kinds_to_ignore
        self.params["attr_name"] = self.attribute_name
        self.params["at"] = self.at.to_string()
        self.params["branch_name"] = self.branch.name
        self.params["global_branch_name"] = GLOBAL_BRANCH_NAME

        self.params["user_id"] = self.user_id

        self.params["rel_props"] = {
            "branch": self.branch.name,
            "branch_level": self.branch.hierarchy_level,
            "status": RelationshipStatus.DELETED.value,
            "from": self.at.to_string(),
            "from_user_id": self.user_id,
        }

        # Set metadata for vertex properties on default/global branch
        self.params["set_metadata"] = self.branch.is_default or self.branch.is_global

        self.params["attribute_edge_types"] = list(GraphAttributeRelationships.model_fields)

        self.add_to_query(self.render_selection())
        stamp_attr, stamp_params = stamp_vertex_metadata("active_attr", at=self.at, operation_ats=self.operation_ats)
        self.params.update(stamp_params)
        stamp_node, stamp_params = stamp_vertex_metadata("active_node", at=self.at, operation_ats=self.operation_ats)
        self.params.update(stamp_params)
        query = """
        WITH active_node, active_attr
        MATCH (active_attr)-[edge]-(peer)
        WITH DISTINCT active_node, active_attr, peer, type(edge) AS edge_type
        CALL (active_attr, peer, edge_type) {
            MATCH (active_attr)-[r]-(peer)
            WHERE type(r) = edge_type AND %(branch_filter)s
            RETURN active_attr as a1, r as r1, peer as p1
            ORDER BY r.branch_level DESC, r.from DESC
            LIMIT 1
        }
        WITH active_node, a1 as active_attr, r1 as rb, p1 as peer_node
        WHERE rb.status = "active" AND type(rb) IN $attribute_edge_types
        WITH active_node, active_attr, rb, peer_node, rb.branch = $branch_name AND rb.from = $at AS created_by_this_load
        // An edge that starts at this migration's timestamp on this branch is only closed, because a deleted edge
        // from the same timestamp would duplicate its path.
        CALL (peer_node, rb, active_attr, created_by_this_load) {
            WITH peer_node, rb, active_attr, created_by_this_load
            WHERE NOT created_by_this_load AND startNode(rb) = peer_node
            %(create_inbound_edge)s
        }
        CALL (peer_node, rb, active_attr, created_by_this_load) {
            WITH peer_node, rb, active_attr, created_by_this_load
            WHERE NOT created_by_this_load AND endNode(rb) = peer_node
            %(create_outbound_edge)s
        }
        FOREACH (i in CASE WHEN rb.branch = $branch_name THEN [1] ELSE [] END |
            SET rb.to = $at, rb.to_user_id = $user_id
        )
        // ------------
        // Set metadata on Attribute and Node vertices if on default/global branch
        // ------------
        WITH active_attr, active_node
        CALL (active_attr, active_node) {
            WITH active_attr, active_node
            WHERE $set_metadata
            %(stamp_attr)s
            %(stamp_node)s
        }
        // ------------
        // Clean up branch-agnostic edges when they become unreachable
        // ------------
        WITH collect(DISTINCT active_attr) AS agnostic_candidates
        %(close_unretained_agnostic_fields)s
        UNWIND agnostic_candidates AS active_attr
        RETURN DISTINCT active_attr
        """ % {
            "branch_filter": branch_filter,
            "close_unretained_agnostic_fields": CLOSE_UNRETAINED_AGNOSTIC_FIELDS,
            "stamp_attr": stamp_attr,
            "stamp_node": stamp_node,
            "create_inbound_edge": db.dialect.create_typed_edge(
                start="peer_node",
                end="active_attr",
                expression="type(rb)",
                edge_types=list(GraphAttributeRelationships.model_fields),
                updates="SET new_edge = $rel_props",
            ),
            "create_outbound_edge": db.dialect.create_typed_edge(
                start="active_attr",
                end="peer_node",
                expression="type(rb)",
                edge_types=list(GraphAttributeRelationships.model_fields),
                updates="SET new_edge = $rel_props",
            ),
        }
        self.add_to_query(query)
