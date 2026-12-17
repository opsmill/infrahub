from __future__ import annotations

import re

# ruff: noqa: ARG002
from .base import DatabaseDialect


def _explicit_edge_branches(variable: str, following_step: str) -> tuple[re.Pattern[str], str]:
    """Replace the `WITH *` of the edge branches step inside a `COLLECT { }` by the variables it keeps.

    Memgraph drops the variables matched in a `COLLECT { }` on `WITH *`. `variable` is the vertex the step goes on to
    read, and `following_step` the start of the step that follows.
    """
    pattern = re.compile(
        r"WITH \*(, edge\.branch AS edge_branch, edge\.from AS edge_from, edge\.to AS edge_to\n\s*)"
        r"WITH \*(, CASE(?:(?!END AS edge_branches).)*END AS edge_branches\n\s*WHERE [^\n]*\n\s*)"
        rf"({re.escape(following_step)})",
        re.DOTALL,
    )
    keep_first = f"edge, hidden, branch_windows, {variable}"
    keep_second = f"hidden, branch_windows, {variable}, edge_branch, edge_from, edge_to"
    return pattern, rf"WITH {keep_first}\1WITH {keep_second}\2\3"


def _carry_outer_variables(vertex: str, variables: str) -> tuple[re.Pattern[str], str]:
    """Keep the variables of the enclosing query through the first `WITH`s of a `COLLECT { }`.

    Memgraph fails to plan a filter on one of these variables once a `WITH` of the `COLLECT { }` has not listed it.
    """
    pattern = re.compile(rf"WITH DISTINCT {vertex}\n(\s*)WITH {vertex}, COLLECT \{{")
    return pattern, rf"WITH DISTINCT {vertex}, {variables}\n\1WITH {vertex}, {variables}, COLLECT {{"


# Memgraph requires a WITH before an ORDER BY that follows a WITH ... WHERE
MEMGRAPH_REGEX_REPLACEMENTS = (
    (
        re.compile(r"(WHERE updated_at_val IS NOT NULL\n)(\s*)(ORDER BY updated_at_val DESC)"),
        r"\1\2WITH updated_at_val, updated_by_val\n\2\3",
    ),
    (
        re.compile(
            r"(OPTIONAL MATCH [^\n]*\n\s*WHERE [^\n]*\n)"
            r"(\s*)(ORDER BY r\.branch_level DESC, r\.from DESC, r\.status ASC\n\s*LIMIT 1\n\s*RETURN r IS NOT NULL)"
        ),
        r"\1\2WITH r\n\2\3",
    ),
    # reverse() only accepts a string on Memgraph
    (re.compile(r"reverse\(range\(0, ([^()]+)\)\)"), r"range(\1, 0, -1)"),
    _carry_outer_variables(
        vertex="element_attr", variables="element, node_branches, deleting_branches, branch_windows"
    ),
    _carry_outer_variables(vertex="rel", variables="node, element, node_branches, deleting_branches, branch_windows"),
    _explicit_edge_branches(variable="peer", following_step="WITH peer.uuid AS element_value"),
    _explicit_edge_branches(variable="av", following_step='WITH CASE WHEN av.value = $null_value THEN "" ELSE'),
)


class MemgraphDialect(DatabaseDialect):
    def index_hint(self, variable: str, label: str, prop: str, *, seek: bool = False) -> str:
        return ""

    def transaction_clause(self, batch_size: str, *, in_transaction: bool = False) -> str:
        return ""

    def select_batched_query(self, batched: str, single: str, *, in_transaction: bool = False) -> str:
        return single

    def select_query(self, neo4j: str, memgraph: str) -> str:
        return memgraph

    def adapt_index_hints(self, query: str) -> str:
        for pattern, replacement in MEMGRAPH_REGEX_REPLACEMENTS:
            query = pattern.sub(replacement, query)
        return "\n".join(
            line for line in query.splitlines() if not line.strip().startswith(("USING INDEX ", "USING SCAN "))
        )

    def bound_edge_match(self, pattern: str) -> str:
        return ""

    def relationship_type(self, expression: str) -> str:
        return ""

    def relationship_type_filter(self, variable: str, expression: str) -> str:
        return f"type({variable}) = {expression} AND"

    def create_property_edges(self, edge_types: list[str], property_updates: str) -> str:
        return "\n".join(
            f"FOREACH (_ IN CASE WHEN edge_type = '{edge_type}' THEN [1] ELSE [] END |\n"
            f"CREATE (field)-[new_e:{edge_type}]->(child)\n{property_updates}\n)"
            for edge_type in edge_types
        )

    def rollback_query(self, query: str, property_name: str, *, delete: bool) -> str:
        operation = (
            """FOREACH (edge IN edges | DELETE edge)
WITH endpoints
UNWIND endpoints AS endpoint
WITH DISTINCT endpoint
WHERE NOT exists((endpoint)--())
DELETE endpoint"""
            if delete
            else "UNWIND edges AS edge\nSET edge.to = NULL, edge.to_user_id = NULL"
        )
        return f"""
UNWIND $rollback_branches AS rollback_branch
MATCH (src)-[edge {{branch: rollback_branch.name}}]->(dst)
WHERE (rollback_branch.exact AND edge.{property_name} IN $ats)
   OR (NOT rollback_branch.exact AND edge.{property_name} >= $earliest_at)
WITH collect(DISTINCT edge) AS edges, collect(DISTINCT src) + collect(DISTINCT dst) AS endpoints
CALL (endpoints) {{
    UNWIND endpoints AS endpoint
    OPTIONAL MATCH (endpoint:Attribute|Relationship)-[:HAS_ATTRIBUTE|IS_RELATED]-(owner:Node)
    WHERE owner.updated_at IN $ats
    UNWIND [endpoint, owner] AS restore_vertex
    WITH DISTINCT restore_vertex
    WHERE restore_vertex.updated_at IN $ats
    SET restore_vertex.updated_at = restore_vertex.previous_updated_at,
        restore_vertex.updated_by = restore_vertex.previous_updated_by
    SET restore_vertex.previous_updated_at = NULL, restore_vertex.previous_updated_by = NULL
}}
WITH edges, endpoints
{operation}
"""

    def duplicate_node_creation(self, kind_labels: dict[str, list[str]]) -> str:
        branches = []
        for index, labels in enumerate(kind_labels.values()):
            escaped_labels = ":".join(f"`{label.replace('`', '``')}`" for label in sorted(set(labels)))
            branches.append(
                f"""
                WITH active_node, target
                WHERE active_node.kind = $duplicate_kind_{index}
                CREATE (new_node:Node:{escaped_labels} {{
                    uuid: active_node.uuid, kind: target.new_kind,
                    namespace: target.new_namespace, branch_support: target.new_branch_support
                }})
                RETURN new_node
                """
            )
        return "CALL (active_node, target) {\n" + "\nUNION ALL\n".join(branches) + "\n}"

    def create_typed_edge(self, start: str, end: str, expression: str, edge_types: list[str], updates: str) -> str:
        return "\n".join(
            f"FOREACH (_ IN CASE WHEN {expression} = '{edge_type}' THEN [1] ELSE [] END |\n"
            f"CREATE ({start})-[new_edge:{edge_type}]->({end})\n{updates}\n)"
            for edge_type in edge_types
        )

    def create_typed_edge_returning(
        self, start: str, end: str, source: str, edge_types: list[str], properties: str
    ) -> str:
        branches = [
            f"WITH {start}, {end}, {source} WHERE type({source}) = '{edge_type}'\n"
            f"CREATE ({start})-[new_edge:{edge_type} {properties}]->({end}) RETURN new_edge"
            for edge_type in edge_types
        ]
        return f"CALL ({start}, {end}, {source}) {{\n" + "\nUNION ALL\n".join(branches) + "\n}"
