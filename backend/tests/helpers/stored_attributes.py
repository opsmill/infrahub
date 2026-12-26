from __future__ import annotations

from typing import TYPE_CHECKING, Any

from infrahub.core.query.node import NodeListGetAttributeQuery

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase

CALCULATED_ATTRIBUTES = frozenset({"display_label", "human_friendly_id"})


async def read_stored_attribute_values(
    db: InfrahubDatabase, branch: Branch, node_ids: Sequence[str]
) -> dict[str, dict[str, list[Any]]]:
    """Return the values that a branch holds for each node, by the ID of the node and the name of the attribute.

    An attribute that the schema does not have is included. A name has several values when the node holds several
    active attributes with that name. A node with no active attribute is left out, such as a deleted node.
    """
    query = await NodeListGetAttributeQuery.init(db=db, branch=branch, ids=list(node_ids), group_values=True)
    await query.execute(db=db)
    values_by_node: dict[str, dict[str, list[Any]]] = {}
    for result in query.get_results():
        values = values_by_node.setdefault(result.get_as_type("node_uuid", str), {})
        attributes: list[dict[str, Any]] = result.get_as_list_of_type(label="attributes", return_type=dict)
        for attribute in attributes:
            if attribute["name"] not in CALCULATED_ATTRIBUTES:
                values.setdefault(attribute["name"], []).append(attribute["value"])
    return values_by_node
