from __future__ import annotations

import re

from infrahub.core.constants.database import DatabaseEdgeType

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


EDGE_TYPES = [edge_type.value for edge_type in DatabaseEdgeType]
_DYNAMIC_TYPE = r"\$\(([^()\n]+(?:\([^()\n]*\))?)\)"


def _create_typed_edge(match: re.Match[str]) -> str:
    """Create the edge with one statement for each relationship type, as Memgraph has no dynamic relationship type."""
    start, left, variable, expression, right, end, updates = match.groups()
    return "\n".join(
        f"FOREACH (_ IN CASE WHEN {expression} = '{edge_type}' THEN [1] ELSE [] END |\n"
        f"CREATE {start}{left}[{variable}:{edge_type}]{right}{end}{updates}\n)"
        for edge_type in EDGE_TYPES
    )


def _match_typed_edge(match: re.Match[str]) -> str:
    """Match the edge without a type and filter on its type, as Memgraph has no dynamic relationship type."""
    opening, variable, expression, rest, indentation = match.groups()
    return f"{opening}{variable}{rest}{indentation}WHERE type({variable}) = {expression} AND "


def _move_node_filter(match: re.Match[str]) -> str:
    """Move the WHERE of a node pattern into the WHERE of its MATCH, as Memgraph has no WHERE inside a node pattern."""
    variable, labels, node_filter, match_filter = match.groups()
    if match_filter is None:
        return f"MATCH ({variable}{labels}) WHERE {node_filter}"
    return f"MATCH ({variable}{labels}) WHERE ({node_filter}) AND ({match_filter})"


# Memgraph requires a WITH before an ORDER BY that follows a WITH ... WHERE
MEMGRAPH_REGEX_REPLACEMENTS = (
    (
        re.compile(
            r"(WITH one_details\[0\] AS updated_at_val(, one_details\[1\] AS updated_by_val)?\n"
            r"\s*WHERE updated_at_val IS NOT NULL\n)(\s*)(ORDER BY updated_at_val DESC)"
        ),
        lambda match: (
            f"{match.group(1)}{match.group(3)}WITH updated_at_val{', updated_by_val' if match.group(2) else ''}\n"
            f"{match.group(3)}{match.group(4)}"
        ),
    ),
    (
        re.compile(
            r"(OPTIONAL MATCH [^\n]*\n\s*WHERE (?:(?!ORDER BY)[^\n]*\n)+?)"
            r"(\s*)(ORDER BY r\.branch_level DESC, r\.from DESC, r\.status ASC\n\s*LIMIT 1\n\s*RETURN r IS NOT NULL)"
        ),
        r"\1\2WITH r\n\2\3",
    ),
    # No IN TRANSACTIONS on Memgraph
    (re.compile(r"\}\s*IN TRANSACTIONS OF [^\n]+ ROWS"), "}"),
    # No IS :: type check on Memgraph
    (re.compile(r"(\w+(?:\.\w+)*) IS :: (STRING|INTEGER|FLOAT|BOOLEAN)"), r"valueType(\1) = '\2'"),
    (
        re.compile(rf"CREATE (\([^\n]*?\))(<?-)\[(\w+):{_DYNAMIC_TYPE}\](->?)(\([^\n]*\))((?:\n\s*SET \3[^\n]*)*)"),
        _create_typed_edge,
    ),
    (re.compile(rf"(\[\s*)(\w+):{_DYNAMIC_TYPE}([^\]\n]*\][^\n]*\n)(\s*)WHERE "), _match_typed_edge),
    # Memgraph does not accept a MATCH after an OPTIONAL MATCH, so the OPTIONAL MATCH moves after the next MATCH
    (
        re.compile(
            r"(OPTIONAL MATCH \(source_rel\)[^\n]*\n\s*WHERE [^\n]*\n)"
            r"((?:\s*//[^\n]*\n)*)"
            r"(\s*MATCH [^\n]*\n(?:[^\n]*\n)*?\s*WHERE k_ir1[^\n]*\n)"
        ),
        r"\2\3\1",
    ),
    (
        re.compile(
            r"(OPTIONAL MATCH \(:Node \{uuid: node_uuid\}\)\n(?:[^\n]*\n){2}\s*WHERE [^\n]*\n)"
            r"((?:\s*//[^\n]*\n)*)"
            r"(\s*MATCH [^\n]*\n(?:[^\n]*\n)*?\s*WHERE k_ir1[^\n]*\n)"
        ),
        r"\2\3\1",
    ),
    # A later clause does not read what a subquery wrote earlier in the same Memgraph statement, so the conflicts of
    # a relationship are counted from the conflicts, not from the counts that the subquery wrote on its elements
    (
        re.compile(
            r"OPTIONAL MATCH \(dr\)-\[:DIFF_HAS_ELEMENT\]->\(conflict_dre:DiffRelationshipElement \{contains_conflict: TRUE\}\)"
            r"(\s*)WITH dr, sum\(conflict_dre\.num_conflicts\) AS num_conflicts"
        ),
        r"OPTIONAL MATCH (dr)-[:DIFF_HAS_ELEMENT]->(:DiffRelationshipElement)-[*..4]->(conflict_dc:DiffConflict)"
        r"\1WITH dr, count(conflict_dc) AS num_conflicts",
    ),
    # Memgraph sets an imported variable to null after a subquery that starts with an OPTIONAL MATCH, so the subquery
    # imports its variables again with a WITH
    (
        re.compile(r"(CALL \(([\w, ]+)\) \{\n)(\s*)(OPTIONAL MATCH )"),
        r"\1\3WITH \2\n\3\4",
    ),
    # Memgraph mixes up a variable that a subquery declares with a variable of the same name outside it, so the subquery
    # that counts the statuses of a node uses its own name for the edge
    (
        re.compile(
            r"(CALL \(n\) \{\n\s*OPTIONAL MATCH \(:Root\)<-\[)diff_rel(:IS_PART_OF \{branch: \$branch_name\}\]-\(n\)"
            r"\n\s*WITH )diff_rel(\n\s*ORDER BY )diff_rel(\.from ASC\n\s*WITH collect\()diff_rel"
        ),
        r"\1inner_rel\2inner_rel\3inner_rel\4inner_rel",
    ),
    # Memgraph does not accept ORDER BY or LIMIT right after a MATCH of a schema maintenance query
    (
        re.compile(r"(MATCH \(a\)-\[e:HAS_VALUE\]->\(:AttributeValue\)\n)(\s*)(ORDER BY e\.from ASC)"),
        r"\1\2WITH e\n\2\3",
    ),
    (
        re.compile(
            r"(\s*)(ORDER BY e2\.branch_level DESC, e1\.branch_level DESC, e2\.from DESC, e1\.from DESC)"
            r"\s*(RETURN av\.value AS \w+)\s*LIMIT 1"
        ),
        r"\1WITH av, e1, e2\1\2\1LIMIT 1\1\3",
    ),
    (
        re.compile(
            r"(\s*)(ORDER BY r1\.from DESC, r1\.status ASC, r2\.from DESC, r2\.status ASC)"
            r"\s*LIMIT 1(\s*RETURN name_value\.value AS \w+)"
        ),
        r"\1WITH name_value, r1, r2\1\2\1LIMIT 1\3",
    ),
    (
        re.compile(
            r"(\s*)(ORDER BY r1\.from DESC, r1\.status ASC, r2\.from DESC, r2\.status ASC)"
            r"\s*LIMIT 1(\s*RETURN peer AS schema_vertex)"
        ),
        r"\1WITH peer, r1, r2\1\2\1LIMIT 1\3",
    ),
    (
        re.compile(r"(\s*)(ORDER BY is_part_of\.from DESC)\s*RETURN is_part_of\s*LIMIT 1"),
        r"\1WITH is_part_of\1\2\1LIMIT 1\1RETURN is_part_of",
    ),
    (
        re.compile(r"(MATCH \(root:Root\)\n)(LIMIT 1\n)(WITH root\.default_branch AS default_branch)"),
        r"\1WITH root\n\2\3",
    ),
    # Memgraph does not accept ORDER BY right after a CALL subquery
    (
        re.compile(r"^\}\nORDER BY depth ASC, hops\[-1\]", re.MULTILINE),
        "}\nWITH start_node_uuid, start_node_kind, hops, depth\nORDER BY depth ASC, hops[-1]",
    ),
    (
        re.compile(
            r"(OPTIONAL MATCH \(maybe_parent\)-\[r1:HAS_ATTRIBUTE\][^\n]*\n\s*WHERE (?:(?!ORDER BY)[^\n]*\n)+?)"
            r"(\s*)(ORDER BY r1\.branch_level DESC)"
        ),
        r"\1\2WITH av, r1, r2\n\2\3",
    ),
    # IN needs a list on Memgraph, and the map holds one kind for each node
    (re.compile(r"(\w+\.kind) IN (\$node_identifiers_map\[[^\]]+\])"), r"\1 = \2"),
    # No WHERE inside a node pattern on Memgraph
    (re.compile(r"MATCH \((\w+)(:[\w:|]*) WHERE ([^()\n]+)\)(?:\n\s*WHERE ([^\n]+))?"), _move_node_filter),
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
