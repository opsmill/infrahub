from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from infrahub import config
from infrahub.core.constants import GLOBAL_BRANCH_NAME, NODE_KIND_REGEX, InfrahubKind
from infrahub.core.constants.database import DatabaseEdgeType
from infrahub.core.migrations.shared import ArbitraryMigration, MigrationInput, MigrationResult
from infrahub.core.query import Query, QueryType

if TYPE_CHECKING:
    from infrahub.database import InfrahubDatabase

SINGLE_EDGE_TYPES = (
    DatabaseEdgeType.HAS_VALUE,
    DatabaseEdgeType.IS_PROTECTED,
    DatabaseEdgeType.HAS_OWNER,
    DatabaseEdgeType.HAS_SOURCE,
)
"""The edge types of which an attribute had one edge on a branch in the releases whose rename copied the inherited
edge: an attribute had one value, one protected flag, one owner and one source."""
EDGE_TYPES = "|".join(edge_type.value for edge_type in SINGLE_EDGE_TYPES)
KIND_PATTERN = re.compile(NODE_KIND_REGEX)
MAX_NODES_PER_TRANSACTION = 500
"""The most nodes that one transaction reads: each node adds the edges of its renamed attributes to the transaction."""

TIED_EDGES = """
// The attribute vertices that a rename can have created: a name of a renamed attribute, on a node of its kind
MATCH (node)-[:HAS_ATTRIBUTE]->(a:Attribute)
WHERE a.name IN $attribute_names
WITH DISTINCT node, a
// Two open active edges of one type that start at the same time on one branch: no other write leaves this pair
MATCH (a)-[e:%(edge_types)s]->(peer)
WHERE e.status = "active" AND e.to IS NULL
AND EXISTS {
    MATCH (a)-[tied:%(edge_types)s]->()
    WHERE tied <> e AND type(tied) = type(e) AND tied.status = "active" AND tied.to IS NULL
        AND tied.branch = e.branch AND tied.from = e.from
}
""" % {"edge_types": EDGE_TYPES}
"""Cypher that reads the attributes of `node` and keeps one row for each open active edge of a renamed attribute to
its value, its protected flag, an owner or a source, when the attribute has another such edge of the same type on the
same branch that starts at the same time."""


@dataclass(frozen=True)
class RenamedAttributes:
    """Where the attributes that a schema change renamed are: the labels of their nodes, and the names each one had."""

    node_labels: tuple[str, ...]
    name_groups: tuple[tuple[str, ...], ...]

    def render_node_match(self) -> str:
        """Return the Cypher that binds `node` to each node that can hold a renamed attribute."""
        return f"MATCH (node:{'|'.join(self.node_labels)})"

    def get_attribute_names(self) -> list[str]:
        """Return every name that a renamed attribute had."""
        return sorted({name for group in self.name_groups for name in group})

    def get_names_of_same_attribute(self) -> dict[str, list[str]]:
        """Return, for each name, the names that the attributes with this name had, this name included."""
        names: dict[str, set[str]] = {}
        for group in self.name_groups:
            for name in group:
                names.setdefault(name, set()).update(group)
        return {name: sorted(same_attribute_names) for name, same_attribute_names in names.items()}


@dataclass(frozen=True)
class TiedAttributeEdges:
    """The attributes of a kind that hold several values, protected flags, owners or sources on one branch."""

    branch: str
    node_kind: str
    attribute_name: str
    edge_type: str
    nb_attributes: int


class RenamedSchemaAttributesQuery(Query):
    """Return the kind and the names of each attribute that a schema change renamed on any branch.

    The name of a renamed attribute has edges to several values in the stored schema. The kinds and the names are
    those of any time and any branch, so the rows cover every attribute vertex that a rename created.
    """

    name = "migration_090_renamed_schema_attributes"
    type = QueryType.READ
    insert_return = False
    insert_limit = False

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        query = """
MATCH (schema_attr:SchemaAttribute)-[:HAS_ATTRIBUTE]->(:Attribute {name: "name"})-[:HAS_VALUE]->(name_value:AttributeValue)
// a seek on the name of the attribute vertices would read the `name` attribute of every node
USING SCAN schema_attr:SchemaAttribute
WITH schema_attr, collect(DISTINCT name_value.value) AS attribute_names
WHERE size(attribute_names) > 1
MATCH (schema_attr)-[:IS_RELATED]-(:Relationship {name: "schema__node__attributes"})
    -[:IS_RELATED]-(schema_node:SchemaNode|SchemaGeneric)
MATCH (schema_node)-[:HAS_ATTRIBUTE]->(:Attribute {name: "namespace"})-[:HAS_VALUE]->(namespace:AttributeValue)
MATCH (schema_node)-[:HAS_ATTRIBUTE]->(:Attribute {name: "name"})-[:HAS_VALUE]->(kind_name:AttributeValue)
RETURN DISTINCT namespace.value + kind_name.value AS kind, attribute_names
ORDER BY kind
        """
        self.add_to_query(query)
        self.return_labels = ["kind", "attribute_names"]

    def get_renamed_attributes(self) -> RenamedAttributes:
        """Return the labels and the names to search, both empty when no attribute was renamed."""
        kinds = {result.get_as_type("kind", str) for result in self.get_results()}
        name_groups = {tuple(sorted(result.get_as_type("attribute_names", list))) for result in self.get_results()}
        if not kinds:
            return RenamedAttributes(node_labels=(), name_groups=())
        # A stored kind is rendered as a label, and a profile or a template of any kind can hold the attribute.
        labels = {kind for kind in kinds if KIND_PATTERN.fullmatch(kind)} | {
            InfrahubKind.PROFILE,
            InfrahubKind.OBJECTTEMPLATE,
            InfrahubKind.OBJECTCOMPONENTTEMPLATE,
        }
        return RenamedAttributes(node_labels=tuple(sorted(labels)), name_groups=tuple(sorted(name_groups)))


class DeleteCopiedAttributeEdgesQuery(Query):
    """Delete the inherited value, protected flag, owner and source that a rename copied to an attribute.

    A rename of an attribute on a branch copied each active edge of the attribute to the new attribute vertex. When
    the branch had changed the value, the protected flag, the owner or the source, the copy included the edge that
    the branch inherits, so the new attribute holds two edges of that type that start at the same time. A read
    returns either of the two values or flags, and both owners or sources. A merge then wrote both on the default
    branch.

    The other attribute vertices of the node that are read are those of the same attribute: the ones with a name that
    this attribute had. An edge of a branch is a copy when one of them has an open `deleted` edge of that branch to the same peer, which the rename
    wrote to hide the inherited edge. An edge of the default branch is a copy when one of them has an edge of the
    default branch to the same peer that ends when the copy starts, which the merge closed. The attribute must also
    hold a peer that this other vertex never held on the default branch or on the global branch, which is the peer
    that the branch wrote. Without one, the default branch also read the peer of the branch, and its edges do not
    tell which peer the merge kept.

    The copies are deleted only when the attribute keeps another edge. The inherited edge itself stays on the
    attribute vertex that the rename ended. Each transaction handles the nodes of one batch, so this query cannot run
    inside an explicit transaction. A second run finds no copy, because an attribute with a deleted copy holds one
    edge.
    """

    name = "migration_090_delete_copied_attribute_edges"
    type = QueryType.WRITE
    insert_return = False
    insert_limit = False

    def __init__(self, renamed_attributes: RenamedAttributes, batch_size: int, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.params["attribute_names"] = renamed_attributes.get_attribute_names()
        self.params["names_of_same_attribute"] = renamed_attributes.get_names_of_same_attribute()
        self.params["batch_size"] = batch_size
        self.params["global_branch"] = GLOBAL_BRANCH_NAME
        query = """
%(node_match)s
// One transaction for each batch of nodes, so that the memory of the query does not grow with the number of nodes
CALL (node) {
    %(tied_edges)s
    // Read the edges of the other attribute vertices from the node: a value, a flag, an owner or a source vertex is
    // shared by many attributes, and an expansion from it would read the edges of all of them. Only a vertex with a
    // name that this attribute had can be the one that the rename ended: another attribute of the node can hold an
    // edge to the same value, flag, owner or source
    CALL (node, a, e) {
        MATCH (node)-[:HAS_ATTRIBUTE]->(previous:Attribute)
        WHERE previous <> a AND previous.name IN $names_of_same_attribute[a.name]
        WITH DISTINCT previous
        MATCH (previous)-[other:%(edge_types)s]->(other_peer)
        // A read of a branch also returns the edges of the global branch
        WHERE type(other) = type(e) AND other.branch IN [e.branch, $global_branch]
        RETURN collect({
            previous: previous, peer: other_peer, branch: other.branch, status: other.status, to: other.to
        }) AS previous_edges
    }
    WITH a, e, peer, previous_edges, [
        (a)-[tied:%(edge_types)s]->(tied_peer)
        WHERE type(tied) = type(e) AND tied.status = "active" AND tied.to IS NULL
            AND tied.branch = e.branch AND tied.from = e.from
        | tied_peer
    ] AS tied_peers
    // Decide for each tied edge whether the rename copied it from the edge that the branch inherits
    WITH a, e, CASE
        // On a branch, the rename hid the inherited edge of the previous attribute vertex with a `deleted` edge
        WHEN e.branch_level > 1 THEN any(
            hidden IN previous_edges
            WHERE hidden.branch = e.branch AND hidden.peer = peer AND hidden.status = "deleted"
                AND hidden.to IS NULL
        )
        // On the default branch, the merge closed the edge of the previous attribute vertex when it wrote the copy
        ELSE any(
            ended IN previous_edges
            WHERE ended.branch = e.branch AND ended.peer = peer AND ended.status = "active" AND ended.to = e.from
                // A tied peer that the previous vertex never held, on the default branch or on the global branch,
                // is the one that the branch wrote; without one, the edges of the previous vertex do not tell which
                // peer the merge kept
                AND any(
                    written_peer IN tied_peers
                    WHERE none(
                        earlier IN previous_edges
                        WHERE earlier.previous = ended.previous AND earlier.peer = written_peer
                    )
                )
        )
    END AS is_copy
    // One row for each group of tied edges; a group whose edges all look like copies keeps them, so that no
    // attribute loses its value
    WITH a, type(e) AS edge_type, e.branch AS branch, e.from AS from,
        collect(e) AS tied_edges, collect(CASE WHEN is_copy THEN e END) AS copies
    WHERE size(copies) > 0 AND size(copies) < size(tied_edges)
    UNWIND copies AS copy
    WITH branch, copy
    DELETE copy
    RETURN branch, count(*) AS nb_edges
} IN TRANSACTIONS OF $batch_size ROWS
RETURN branch, sum(nb_edges) AS nb_edges
ORDER BY branch
        """ % {
            "node_match": renamed_attributes.render_node_match(),
            "tied_edges": TIED_EDGES,
            "edge_types": EDGE_TYPES,
        }
        self.add_to_query(query)
        self.return_labels = ["branch", "nb_edges"]

    def get_deleted_edges(self) -> list[tuple[str, int]]:
        """Return the number of deleted edges of each branch."""
        return [
            (result.get_as_type("branch", str), result.get_as_type("nb_edges", int)) for result in self.get_results()
        ]


class TiedAttributeEdgesQuery(Query):
    """Count, by branch, kind, attribute and edge type, the renamed attributes that hold several edges of one type.

    Each transaction reads the nodes of one batch, so this query cannot run inside an explicit transaction.
    """

    name = "migration_090_tied_attribute_edges"
    type = QueryType.READ
    insert_return = False
    insert_limit = False

    def __init__(self, renamed_attributes: RenamedAttributes, batch_size: int, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.params["attribute_names"] = renamed_attributes.get_attribute_names()
        self.params["batch_size"] = batch_size
        query = """
%(node_match)s
// One transaction for each batch of nodes, so that the memory of the query does not grow with the number of nodes
CALL (node) {
    %(tied_edges)s
    WITH DISTINCT e.branch AS branch, node.kind AS node_kind, a.name AS attribute_name, type(e) AS edge_type, a
    RETURN branch, node_kind, attribute_name, edge_type, count(a) AS nb_attributes_of_batch
} IN TRANSACTIONS OF $batch_size ROWS
RETURN branch, node_kind, attribute_name, edge_type, sum(nb_attributes_of_batch) AS nb_attributes
ORDER BY branch, node_kind, attribute_name, edge_type
        """ % {"node_match": renamed_attributes.render_node_match(), "tied_edges": TIED_EDGES}
        self.add_to_query(query)
        self.return_labels = ["branch", "node_kind", "attribute_name", "edge_type", "nb_attributes"]

    def get_tied_edges(self) -> list[TiedAttributeEdges]:
        return [
            TiedAttributeEdges(
                branch=result.get_as_type("branch", str),
                node_kind=result.get_as_type("node_kind", str),
                attribute_name=result.get_as_type("attribute_name", str),
                edge_type=result.get_as_type("edge_type", str),
                nb_attributes=result.get_as_type("nb_attributes", int),
            )
            for result in self.get_results()
        ]


class Migration090(ArbitraryMigration):
    """Delete the inherited value, protected flag, owner and source that a rename copied to an attribute on a branch.

    The attributes that still hold several edges of one of these types after the delete are logged and left as they
    are.
    """

    name: str = "090_delete_copied_edges_of_renamed_attributes"
    description: str = "Delete the inherited value, flag, owner and source that a rename copied to an attribute"
    minimum_version: int = 89

    async def validate_migration(self, db: InfrahubDatabase) -> MigrationResult:  # noqa: ARG002
        return MigrationResult()

    async def execute(self, migration_input: MigrationInput) -> MigrationResult:
        db = migration_input.db
        console = migration_input.console
        try:
            renamed_query = RenamedSchemaAttributesQuery()
            await renamed_query.execute(db=db)
            renamed_attributes = renamed_query.get_renamed_attributes()
            if not renamed_attributes.node_labels:
                console.log("No attribute was renamed in the schema, so no attribute holds a copied edge.")
                return MigrationResult()
            batch_size = min(config.SETTINGS.database.query_size_limit, MAX_NODES_PER_TRANSACTION)
            delete_query = DeleteCopiedAttributeEdgesQuery(renamed_attributes=renamed_attributes, batch_size=batch_size)
            await delete_query.execute(db=db)
            deleted_edges = delete_query.get_deleted_edges()
            nb_deleted = sum(nb_edges for _, nb_edges in deleted_edges)
            console.log(
                f"Deleted {nb_deleted} copied value, protected flag, owner or source edge(s) of renamed attributes."
            )
            for branch, nb_edges in deleted_edges:
                console.log(f"  branch {branch}: {nb_edges}")

            tied_query = TiedAttributeEdgesQuery(renamed_attributes=renamed_attributes, batch_size=batch_size)
            await tied_query.execute(db=db)
            tied_edges = tied_query.get_tied_edges()
            if tied_edges:
                console.log(
                    "Attributes that still hold several values, protected flags, owners or sources on one branch:"
                )
            for tied in tied_edges:
                console.log(
                    f"  {tied.node_kind}.{tied.attribute_name}, branch {tied.branch}, {tied.edge_type}:"
                    f" {tied.nb_attributes}"
                )
        # reported through the result so the runner prints it against this migration
        except Exception as exc:  # noqa: BLE001
            return MigrationResult(errors=[str(exc)])
        return MigrationResult(nbr_migrations_executed=nb_deleted)
