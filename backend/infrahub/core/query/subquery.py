from __future__ import annotations

from typing import TYPE_CHECKING, Any, Protocol

from infrahub.core.constants.database import DatabaseEdgeType
from infrahub.core.order import METADATA_CREATED_AT, METADATA_UPDATED_AT
from infrahub.core.query import QueryElement, QueryNode, QueryRel

from .attribute import default_attribute_query_filter

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema import AttributeSchema, RelationshipSchema
    from infrahub.database import InfrahubDatabase

# A branch that changes one of these adds its own edge and leaves the default branch's edge open.
VERSIONED_VALUE_EDGE_TYPES = {
    DatabaseEdgeType.HAS_VALUE.value,
    DatabaseEdgeType.IS_PROTECTED.value,
    DatabaseEdgeType.HAS_SOURCE.value,
    DatabaseEdgeType.HAS_OWNER.value,
}


class QueryFilterFunction(Protocol):
    """Builds the query filter for one field; every parameter is keyword-only.

    Returns the query elements, their bound parameters, and the WHERE clauses.
    """

    async def __call__(
        self,
        *,
        db: InfrahubDatabase,
        name: str,
        filter_name: str,
        filter_value: Any,
        branch: Branch | None,
        include_match: bool,
        param_prefix: str,
        partial_match: bool,
    ) -> tuple[list[QueryElement], dict[str, Any], list[str]]: ...


async def build_subquery_filter(
    db: InfrahubDatabase,
    name: str,
    filter_name: str,
    filter_value: Any,
    branch_filter: str,
    field: AttributeSchema | RelationshipSchema | None = None,
    node_alias: str = "n",
    branch: Branch | None = None,
    subquery_idx: int = 1,
    partial_match: bool = False,
    optional_match: bool = False,
    result_prefix: str = "filter",
    extra_tail_properties: dict[str, str] | None = None,
    branch_agnostic: bool = False,
) -> tuple[str, dict[str, Any], str]:
    params = {}
    prefix = f"{result_prefix}{subquery_idx}"

    # If the field is not provided, it means that the query is targeting a special keyword like:: any or attribute
    # Currently any and attribute have the same effect and relationship is not supported yet
    query_filter_function: QueryFilterFunction
    if field:
        query_filter_function = field.get_query_filter
    elif name in ["any", "attribute"]:
        query_filter_function = default_attribute_query_filter
    else:
        raise ValueError("Either a field must be provided or name must be any or attribute")

    field_filter, field_params, field_where = await query_filter_function(
        name=name,
        include_match=False,
        filter_name=filter_name,
        filter_value=filter_value,
        branch=branch,
        param_prefix=prefix,
        db=db,
        partial_match=partial_match,
    )
    params.update(field_params)

    if _compares_latest_value(
        field_filter=field_filter,
        field_where=field_where,
        filter_name=filter_name,
        branch=branch,
        branch_agnostic=branch_agnostic,
        optional_match=optional_match,
    ):
        query = _build_latest_value_filter(
            db=db,
            field_filter=field_filter,
            field_where=field_where,
            branch_filter=branch_filter,
            node_alias=node_alias,
            prefix=prefix,
            extra_tail_properties=extra_tail_properties,
        )
        return query, params, prefix

    field_where.append("all(r IN relationships(path) WHERE (%s))" % branch_filter)
    filter_str = f"({node_alias}:Node {{uuid: {node_alias}.uuid}})" + "".join([str(item) for item in field_filter])
    where_str = " AND ".join(field_where)
    branch_level_str = "reduce(br_lvl = 0, r in relationships(path) | br_lvl + r.branch_level)"
    froms_str = db.render_list_comprehension(items="relationships(path)", item_name="from")
    to_return = f"{prefix}"
    with_extra = ""
    final_with_extra = ""
    is_isnull = filter_name == "isnull"
    if extra_tail_properties or is_isnull:
        tail_node = field_filter[-1]
        with_extra += f", {tail_node.name}"
        final_with_extra += f", latest_node_details[2] AS {tail_node.name}"
    if extra_tail_properties:
        for variable_name, tail_property in extra_tail_properties.items():
            to_return += f", {tail_node.name}.{tail_property} AS {variable_name}"
    match = "MATCH"
    if optional_match or is_isnull:
        match = "OPTIONAL MATCH"
    is_active_filter = "latest_node_details[0] = TRUE"
    if is_isnull and filter_value is True:
        if field is not None and field.is_relationship:
            is_active_filter = "latest_node_details[0] = FALSE OR latest_node_details[0] IS NULL"
        elif field is not None and field.is_attribute:
            is_active_filter = "(latest_node_details[2]).value = 'NULL'"
    query = f"""
    {match} path = {filter_str}
    WHERE {where_str}
    WITH
        {node_alias},
        path,
        {branch_level_str} AS branch_level,
        {froms_str} AS froms,
        all(r IN relationships(path) WHERE r.status = "active") AS is_active{with_extra}
    ORDER BY branch_level DESC, froms[-1] DESC, froms[-2] DESC, is_active DESC
    WITH head(collect([is_active, {node_alias}{with_extra}])) AS latest_node_details
    WHERE {is_active_filter}
    WITH latest_node_details[1] AS {prefix}{final_with_extra}
    RETURN {to_return}
    """
    return query, params, prefix


def ranks_latest_value(branch: Branch | None, branch_agnostic: bool) -> bool:
    """Whether a read by value must rank all value edges of an attribute before comparing the value.

    A branch leaves the default branch's edge to a value it replaced open. A branch-agnostic read keeps matching the
    value first, since ranking edges from every branch would elect another branch's value.
    """
    return branch is not None and not branch.is_default and not branch.is_global and not branch_agnostic


def _compares_latest_value(
    field_filter: list[QueryElement],
    field_where: list[str],
    filter_name: str,
    branch: Branch | None,
    branch_agnostic: bool,
    optional_match: bool,
) -> bool:
    if not ranks_latest_value(branch=branch, branch_agnostic=branch_agnostic):
        return False
    if optional_match or filter_name == "isnull" or len(field_filter) < 2:
        return False

    tail_edge, tail = field_filter[-2], field_filter[-1]
    if not isinstance(tail_edge, QueryRel) or not isinstance(tail, QueryNode) or not tail_edge.labels:
        return False
    return tail_edge.labels[0] in VERSIONED_VALUE_EDGE_TYPES and bool(tail.params or field_where)


def _build_latest_value_filter(
    db: InfrahubDatabase,
    field_filter: list[QueryElement],
    field_where: list[str],
    branch_filter: str,
    node_alias: str,
    prefix: str,
    extra_tail_properties: dict[str, str] | None,
) -> str:
    """Rank all value paths of each attribute that has a path to the filter value, then compare the latest one.

    An attribute is ranked per peer when the filter goes through a relationship.
    """
    tail = field_filter[-1]
    value_predicates = [
        f"{tail.name}.{key} = {QueryElement.render_param_value(value)}" for key, value in (tail.params or {}).items()
    ]
    value_predicates.extend(field_where)
    field_vertices = ", ".join(
        dict.fromkeys(
            [node_alias, *[item.name for item in field_filter[:-1] if isinstance(item, QueryNode) and item.name]]
        )
    )
    start = f"({node_alias}:Node {{uuid: {node_alias}.uuid}})"
    candidate_str = start + "".join([str(item) for item in field_filter])
    candidate_where = " AND ".join([*field_where, f"all(r IN relationships(candidate) WHERE ({branch_filter}))"])
    unfiltered_tail = QueryNode(name=tail.name, labels=tail.labels)
    filter_str = start + "".join([str(item) for item in [*field_filter[:-1], unfiltered_tail]])
    froms_str = db.render_list_comprehension(items="relationships(path)", item_name="from")
    to_return = prefix
    for variable_name, tail_property in (extra_tail_properties or {}).items():
        to_return += f", {tail.name}.{tail_property} AS {variable_name}"

    return f"""
    MATCH candidate = {candidate_str}
    WHERE {candidate_where}
    WITH DISTINCT {field_vertices}
    MATCH path = {filter_str}
    WHERE all(r IN relationships(path) WHERE ({branch_filter}))
    WITH
        {field_vertices},
        {tail.name},
        reduce(br_lvl = 0, r in relationships(path) | br_lvl + r.branch_level) AS branch_level,
        {froms_str} AS froms,
        all(r IN relationships(path) WHERE r.status = "active") AS is_active
    ORDER BY branch_level DESC, froms[-1] DESC, froms[-2] DESC, is_active DESC
    WITH {field_vertices}, head(collect([is_active, {tail.name}])) AS latest_value_details
    WITH {node_alias}, latest_value_details[0] AS is_active, latest_value_details[1] AS {tail.name}
    WHERE is_active = TRUE AND {" AND ".join(value_predicates)}
    WITH {node_alias} AS {prefix}, {tail.name}
    LIMIT 1
    RETURN {to_return}
    """


async def build_subquery_order(
    db: InfrahubDatabase,
    field: AttributeSchema | RelationshipSchema,
    name: str,
    order_by: str,
    branch_filter: str,
    node_alias: str = "n",
    branch: Branch | None = None,
    subquery_idx: int = 1,
    result_prefix: str | None = None,
    extra_tail_properties: dict[str, str] | None = None,
) -> tuple[str, dict[str, Any], str]:
    params = {}
    prefix = result_prefix or f"order{subquery_idx}"

    field_filter, field_params, field_where = await field.get_query_filter(
        db=db,
        name=name,
        include_match=False,
        filter_name=order_by,
        filter_value=None,
        branch=branch,
        param_prefix=prefix,
    )
    params.update(field_params)

    for item in field_filter:
        item.name = None

    tail_node = field_filter[-1]
    if not isinstance(tail_node, QueryNode):
        raise IndexError(f"The last item in field_filter must be a QueryNode not {type(tail_node)}")

    tail_node_name = "last"
    tail_node.name = tail_node_name

    field_where.append("all(r IN relationships(path) WHERE (%s))" % branch_filter)
    filter_str = f"({node_alias}:Node {{uuid: {node_alias}.uuid}})" + "".join([str(item) for item in field_filter])
    where_str = " AND ".join(field_where)
    branch_level_str = "reduce(br_lvl = 0, r in relationships(path) | br_lvl + r.branch_level)"
    froms_str = db.render_list_comprehension(items="relationships(path)", item_name="from")
    to_return_parts = {
        f"{tail_node_name}.{order_by if order_by != 'values' and '__' not in order_by else 'value'}": prefix
    }
    with_parts: dict[str, str | None] = {
        tail_node_name: None,
    }
    if extra_tail_properties:
        # The tail node is always the entry seeded in with_parts above, so it needs no alias.
        for variable_name, tail_property in extra_tail_properties.items():
            to_return_parts[f"{tail_node_name}.{tail_property}"] = variable_name
    with_str_to_alias_parts: list[str] = []
    with_str_alias_parts: list[str] = []
    with_str_from_list_parts: list[str] = ["latest_node_details[0] AS is_active"]
    index = 1
    for k, v in with_parts.items():
        with_str_to_alias_parts.append(f"{k} AS {v}" if v else k)
        alias = v or k
        with_str_alias_parts.append(alias)
        with_str_from_list_parts.append(f"latest_node_details[{index}] AS {alias}")
        index += 1
    with_str_to_alias_parts.append(f"{branch_level_str} AS branch_level")
    with_str_to_alias_parts.append(f"{froms_str} AS froms")
    with_str_to_alias_parts.append("""all(r IN relationships(path) WHERE r.status = "active") AS is_active""")
    with_str_to_alias = ", ".join(with_str_to_alias_parts)
    with_str_alias = ", ".join(with_str_alias_parts)
    with_str_from_list = ", ".join(with_str_from_list_parts)
    to_return_str_parts = []
    for expression, alias in to_return_parts.items():
        to_return_str_parts.append(f"CASE WHEN is_active = TRUE THEN {expression} ELSE NULL END AS {alias}")
    to_return_str = ", ".join(to_return_str_parts)
    query = f"""
    OPTIONAL MATCH path = {filter_str}
    WHERE {where_str}
    WITH {with_str_to_alias}
    ORDER BY branch_level DESC, froms[-1] DESC, froms[-2] DESC, is_active DESC
    WITH head(collect([is_active, {with_str_alias}])) AS latest_node_details
    WITH {with_str_from_list}
    RETURN {to_return_str}
    """
    return query, params, prefix


def build_latest_change(edges: str, branch_filter: str, branch_agnostic: bool) -> str:
    """Return the body of a subquery that finds the latest change of one attribute or relationship.

    It returns one row with `latest_change`: the time, the rank of the user, and the user. Of the changes with the
    same time, one by an account ranks above one by the system user, and a change without a user ranks last. A rebase
    and a merge give the changes of a branch the same time. `latest_change` is NULL when the branch reads no change
    before the requested time.

    Args:
        edges: The pattern that matches the edges of the attribute or relationship as `r`.
        branch_filter: The branch filter on `r`.
        branch_agnostic: Whether the branch filter reads every branch.

    """
    if branch_agnostic:
        is_read = "changed_at IS NOT NULL"
    else:
        is_read = "(r.branch IN $branch0 AND changed_at < $time0) OR (r.branch IN $branch1 AND changed_at < $time1)"
    return f"""
    MATCH {edges}
    WHERE {branch_filter}
    UNWIND [[r.from, r.from_user_id], [r.to, r.to_user_id]] AS change
    WITH r, change[0] AS changed_at, change[1] AS changed_by
    WHERE {is_read}
    // With ORDER BY and LIMIT 1 after the filter, the pipelined runtime of Neo4j 2026.05.0 can lose the row.
    RETURN max([
        changed_at,
        CASE WHEN changed_by IS NULL THEN 0 WHEN changed_by STARTS WITH "__" THEN 1 ELSE 2 END,
        changed_by
    ]) AS latest_change
    """


def build_field_updated_metadata(field_alias: str, edges: str, branch_filter: str, branch_agnostic: bool) -> str:
    """Return the clauses that add `updated_at` and `updated_by` to each row, for one attribute or relationship.

    They remove a row whose attribute or relationship has no change before the requested time.

    Args:
        field_alias: The variable that holds the attribute or relationship.
        edges: The pattern that matches the edges of the attribute or relationship as `r`.
        branch_filter: The branch filter on `r`.
        branch_agnostic: Whether the branch filter reads every branch.

    """
    latest_change = build_latest_change(edges=edges, branch_filter=branch_filter, branch_agnostic=branch_agnostic)
    return f"""
CALL ({field_alias}) {{
    {latest_change}
}}
WITH *, latest_change[0] AS updated_at, latest_change[2] AS updated_by
WHERE updated_at IS NOT NULL
    """


def build_node_latest_change(branch_filter: str, branch_agnostic: bool, node_alias: str = "n") -> str:
    """Return the start of a subquery that finds when a node was last updated on a branch, and by whom.

    It leaves `updated_at` and `updated_by` in scope, and no row for a node without a change before the requested
    time. `updated_by` comes from the latest change of each attribute and relationship: the most recent of these that
    has a user.
    """
    latest_change = build_latest_change(
        edges="(field)-[r]-()", branch_filter=branch_filter, branch_agnostic=branch_agnostic
    )
    return f"""
    MATCH ({node_alias})-[r:HAS_ATTRIBUTE|IS_RELATED]-(field:Attribute|Relationship)
    WHERE {branch_filter}
    WITH DISTINCT field
    CALL (field) {{
        {latest_change}
    }}
    WITH max(latest_change[0]) AS updated_at,
        max(CASE WHEN latest_change[1] > 0 THEN latest_change END)[2] AS updated_by
    WHERE updated_at IS NOT NULL
    """


def build_subquery_order_metadata(
    metadata_field: str,
    branch: Branch,
    branch_filter: str,
    branch_agnostic: bool = False,
    node_alias: str = "n",
    subquery_idx: int = 1,
) -> tuple[str, dict[str, Any], str]:
    if metadata_field not in (METADATA_CREATED_AT, METADATA_UPDATED_AT):
        raise ValueError(f"Unsupported metadata field for ordering: {metadata_field!r}")

    prefix = f"order_metadata_{metadata_field}_{subquery_idx}"

    if branch.is_default or branch.is_global:
        subquery = f"RETURN {node_alias}.{metadata_field} AS {prefix}"
        return subquery, {}, prefix

    if metadata_field == METADATA_CREATED_AT:
        subquery = f"""
        MATCH (:Node {{uuid: {node_alias}.uuid}})-[r:IS_PART_OF {{status: "active"}}]->(:Root)
        WHERE {branch_filter}
        RETURN r.from AS {prefix}
        ORDER BY r.from ASC
        LIMIT 1
        """
        return subquery, {}, prefix

    latest_change = build_node_latest_change(
        branch_filter=branch_filter, branch_agnostic=branch_agnostic, node_alias=node_alias
    )
    subquery = f"""
    {latest_change}
    RETURN updated_at AS {prefix}
    """
    return subquery, {}, prefix
