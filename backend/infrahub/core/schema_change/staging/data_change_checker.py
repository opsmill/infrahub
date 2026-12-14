from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from infrahub.core.constants import GLOBAL_BRANCH_NAME
from infrahub.core.constants.database import DatabaseEdgeType
from infrahub.core.query import Query, QueryType

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.schema.manager import SchemaManager
    from infrahub.core.timestamp import Timestamp
    from infrahub.database import InfrahubDatabase

_NODE_EDGE_TYPES = (DatabaseEdgeType.IS_PART_OF, DatabaseEdgeType.HAS_ATTRIBUTE, DatabaseEdgeType.IS_RELATED)
"""The edge types that have a node vertex at one end."""

_PROPERTY_EDGE_TYPES = (
    DatabaseEdgeType.HAS_VALUE,
    DatabaseEdgeType.IS_PROTECTED,
    DatabaseEdgeType.HAS_SOURCE,
    DatabaseEdgeType.HAS_OWNER,
)
"""The edge types that start at the vertex of an attribute or of a relationship."""

DATA_CHANGE_EDGE_TYPES = (*_NODE_EDGE_TYPES, *_PROPERTY_EDGE_TYPES)
"""The edge types whose start after a time counts as a change to a node."""


def _label(kind: str) -> str:
    return "`" + kind.replace("`", "``") + "`"


@dataclass(frozen=True)
class DataChangeCheck:
    changed: bool
    """Whether one of the nodes read changed."""

    limit_reached: bool
    """Whether the labels have more nodes than the query reads."""


class DataChangedQuery(Query):
    """Return whether a node with one of the labels has an edge of the branches named that started after a time.

    The edges are those of the node vertex to the root, to its attributes and to its relationships, and those of its
    attributes and relationships to their values and properties. A relationship removed on the default branch writes
    no edge and ends its edges, so an edge to a relationship that ended after the time also counts. The query reads at
    most `node_limit` nodes, starting from the label index, and stops at the first node that changed.
    """

    name = "schema-change-data-changed"
    type = QueryType.READ
    insert_return = False
    insert_limit = False

    def __init__(
        self, *, branch_names: Sequence[str], labels: Sequence[str], since: Timestamp, node_limit: int, **kwargs: Any
    ) -> None:
        """Build the query.

        Raises:
            ValueError: When no label is given.

        """
        if not labels:
            raise ValueError("The data changes are read for at least one label")
        super().__init__(**kwargs)
        self.params = {
            "branch_names": list(branch_names),
            "since": since.to_string(),
            "node_limit": node_limit,
            "node_limit_and_one": node_limit + 1,
        }
        query = """
        RETURN EXISTS {
            MATCH (n:%(labels)s)
            WITH n LIMIT $node_limit
            WHERE EXISTS {
                MATCH (n)-[e:%(node_edge_types)s]-()
                WHERE e.branch IN $branch_names
                AND (e.from > $since OR (e.to > $since AND type(e) = "%(is_related)s"))
            } OR EXISTS {
                MATCH (n)-[:%(field_edge_types)s]-()-[e:%(property_edge_types)s]->()
                WHERE e.branch IN $branch_names AND e.from > $since
            }
        } AS data_changed,
        COUNT {
            MATCH (n:%(labels)s)
            WITH n LIMIT $node_limit_and_one
            RETURN n
        } > $node_limit AS limit_reached
        """ % {
            "labels": "|".join(_label(label) for label in labels),
            "node_edge_types": "|".join(edge_type.value for edge_type in _NODE_EDGE_TYPES),
            "is_related": DatabaseEdgeType.IS_RELATED.value,
            "field_edge_types": f"{DatabaseEdgeType.HAS_ATTRIBUTE.value}|{DatabaseEdgeType.IS_RELATED.value}",
            "property_edge_types": "|".join(edge_type.value for edge_type in _PROPERTY_EDGE_TYPES),
        }
        self.add_to_query(query)
        self.return_labels = ["data_changed", "limit_reached"]

    def get_data(self) -> DataChangeCheck:
        result = self.get_result()
        if result is None:
            return DataChangeCheck(changed=False, limit_reached=False)
        return DataChangeCheck(
            changed=result.get_as_type(label="data_changed", return_type=bool),
            limit_reached=result.get_as_type(label="limit_reached", return_type=bool),
        )


class StagedDataChangeChecker:
    """Tells whether a branch changed a node of some kinds after a time, reading a bounded number of nodes."""

    def __init__(self, db: InfrahubDatabase, schema_manager: SchemaManager, node_limit: int) -> None:
        self.db = db
        self.schema_manager = schema_manager
        self.node_limit = node_limit

    async def has_changed(self, *, branch: str, kinds: Sequence[str], since: Timestamp) -> bool | None:
        """Return whether the branch or the global branch changed a node of one of the kinds after `since`.

        A node is of a kind when the kind is its own or a generic that its kind inherits from. A kind that the schema
        of the branch does not hold has no node. The changes that another branch made are not read, so a branch other
        than the default branch does not read those of the default branch. Return `None` when no node read changed and
        the kinds have more nodes than the limit.
        """
        schema = self.schema_manager.get_schema_branch(name=branch)
        labels = sorted({kind for kind in kinds if schema.has(name=kind)})
        if not labels:
            return False
        query = DataChangedQuery(
            branch_names=[branch, GLOBAL_BRANCH_NAME], labels=labels, since=since, node_limit=self.node_limit
        )
        await query.execute(db=self.db)
        check = query.get_data()
        if check.changed:
            return True
        if check.limit_reached:
            return None
        return False
