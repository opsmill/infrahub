from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from infrahub import config
from infrahub.core.constants import NODE_KIND_REGEX, InfrahubKind
from infrahub.core.migrations.query.attribute_rename import SINGLE_PEER_EDGE_TYPES
from infrahub.core.migrations.shared import ArbitraryMigration, MigrationInput, MigrationResult
from infrahub.core.query import Query, QueryType

if TYPE_CHECKING:
    from infrahub.database import InfrahubDatabase

EDGE_TYPES = "|".join(edge_type.value for edge_type in SINGLE_PEER_EDGE_TYPES)
KIND_PATTERN = re.compile(NODE_KIND_REGEX)

TIED_EDGES = """
// The attribute vertices that a rename can have created: a name of a renamed attribute, on a node of its kind
MATCH (node:%%(node_labels)s)-[:HAS_ATTRIBUTE]->(a:Attribute)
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
"""Cypher that keeps one row for each open active edge of a renamed attribute to its value or its protected flag, when
the attribute has another such edge of the same type on the same branch that starts at the same time."""


@dataclass(frozen=True)
class RenamedAttributes:
    """Where the attributes that a schema change renamed are: the labels of their nodes, and the names they had."""

    node_labels: tuple[str, ...]
    attribute_names: tuple[str, ...]

    def render_tied_edges(self) -> str:
        return TIED_EDGES % {"node_labels": "|".join(self.node_labels)}


@dataclass(frozen=True)
class TiedAttributeEdges:
    """The attributes of a kind that hold several values, or several protected flags, on one branch."""

    branch: str
    node_kind: str
    attribute_name: str
    edge_type: str
    nb_attributes: int


class RenamedSchemaAttributesQuery(Query):
    """Return the kinds and the names of the attributes that a schema change renamed on any branch.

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
UNWIND attribute_names AS attribute_name
RETURN DISTINCT namespace.value + kind_name.value AS kind, attribute_name
ORDER BY kind, attribute_name
        """
        self.add_to_query(query)
        self.return_labels = ["kind", "attribute_name"]

    def get_renamed_attributes(self) -> RenamedAttributes:
        """Return the labels and the names to search, both empty when no attribute was renamed."""
        kinds = {result.get_as_type("kind", str) for result in self.get_results()}
        names = {result.get_as_type("attribute_name", str) for result in self.get_results()}
        if not kinds:
            return RenamedAttributes(node_labels=(), attribute_names=())
        # A stored kind is rendered as a label, and a profile or a template of any kind can hold the attribute.
        labels = {kind for kind in kinds if KIND_PATTERN.fullmatch(kind)} | {
            InfrahubKind.PROFILE,
            InfrahubKind.OBJECTTEMPLATE,
        }
        return RenamedAttributes(node_labels=tuple(sorted(labels)), attribute_names=tuple(sorted(names)))


class DeleteCopiedAttributeEdgesQuery(Query):
    """Delete the inherited value and protected flag that a rename copied to an attribute.

    A rename of an attribute on a branch copied each active edge of the attribute to the new attribute vertex. When
    the branch had changed the value or the protected flag, the copy included the edge that the branch inherits, so
    the new attribute holds two values or two flags that start at the same time, and a read returns either of them.
    A merge then wrote both on the default branch.

    An edge of a branch is a copy when another attribute vertex of the same node has an open `deleted` edge of that
    branch to the same peer, which the rename wrote to hide the inherited edge. An edge of the default branch is a
    copy when another attribute vertex of the same node has an edge of the default branch to the same peer that ends
    when the copy starts, which the merge closed. The attribute must also hold a peer that this other vertex never
    held on the default branch, which is the peer that the branch wrote. Without one, the default branch also held
    the value of the branch, and its edges do not tell which peer the merge kept.

    The copies are deleted only when the attribute keeps another edge. The inherited edge itself stays on the
    attribute vertex that the rename ended. The writes are batched, so this query cannot run inside an explicit
    transaction. A second run finds no copy, because an attribute with a deleted copy holds one edge.
    """

    name = "migration_090_delete_copied_attribute_edges"
    type = QueryType.WRITE
    insert_return = False
    insert_limit = False

    def __init__(self, renamed_attributes: RenamedAttributes, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.params["attribute_names"] = list(renamed_attributes.attribute_names)
        self.params["batch_size"] = config.SETTINGS.database.query_size_limit
        query = """
%(tied_edges)s
// Decide for each tied edge whether the rename copied it from the edge that the branch inherits
WITH a, e, CASE
    // On a branch, the rename hid the inherited edge of the previous attribute vertex with a `deleted` edge
    WHEN e.branch_level > 1 THEN EXISTS {
        MATCH (node)-[:HAS_ATTRIBUTE]->(previous:Attribute)-[hidden:%(edge_types)s]->(peer)
        WHERE previous <> a AND type(hidden) = type(e)
            AND hidden.branch = e.branch AND hidden.status = "deleted" AND hidden.to IS NULL
    }
    // On the default branch, the merge closed the edge of the previous attribute vertex when it wrote the copy
    ELSE EXISTS {
        MATCH (node)-[:HAS_ATTRIBUTE]->(previous:Attribute)-[ended:%(edge_types)s]->(peer)
        WHERE previous <> a AND type(ended) = type(e)
            AND ended.branch = e.branch AND ended.status = "active" AND ended.to = e.from
            // A tied peer that the previous vertex never held is the one that the branch wrote; without one, the
            // edges of the previous vertex do not tell which peer the merge kept
            AND EXISTS {
                MATCH (a)-[written:%(edge_types)s]->(written_peer)
                WHERE type(written) = type(e) AND written.status = "active" AND written.to IS NULL
                    AND written.branch = e.branch AND written.from = e.from
                    AND NOT EXISTS {
                        MATCH (previous)-[earlier:%(edge_types)s]->(written_peer)
                        WHERE type(earlier) = type(e) AND earlier.branch = e.branch
                    }
            }
    }
END AS is_copy
// One row for each group of tied edges; a group whose edges all look like copies keeps them, so that no attribute
// loses its value
WITH a, type(e) AS edge_type, e.branch AS branch, e.from AS from,
    collect(e) AS tied_edges, collect(CASE WHEN is_copy THEN e END) AS copies
WHERE size(copies) > 0 AND size(copies) < size(tied_edges)
UNWIND copies AS copy
CALL (copy) {
    DELETE copy
} IN TRANSACTIONS OF $batch_size ROWS
RETURN branch, count(copy) AS nb_edges
ORDER BY branch
        """ % {"tied_edges": renamed_attributes.render_tied_edges(), "edge_types": EDGE_TYPES}
        self.add_to_query(query)
        self.return_labels = ["branch", "nb_edges"]

    def get_deleted_edges(self) -> list[tuple[str, int]]:
        """Return the number of deleted edges of each branch."""
        return [
            (result.get_as_type("branch", str), result.get_as_type("nb_edges", int)) for result in self.get_results()
        ]


class TiedAttributeEdgesQuery(Query):
    """Count, by branch, kind and attribute, the renamed attributes that hold several values or protected flags."""

    name = "migration_090_tied_attribute_edges"
    type = QueryType.READ
    insert_return = False
    insert_limit = False

    def __init__(self, renamed_attributes: RenamedAttributes, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.params["attribute_names"] = list(renamed_attributes.attribute_names)
        query = """
%(tied_edges)s
WITH DISTINCT e.branch AS branch, node.kind AS node_kind, a.name AS attribute_name, type(e) AS edge_type, a
RETURN branch, node_kind, attribute_name, edge_type, count(a) AS nb_attributes
ORDER BY branch, node_kind, attribute_name, edge_type
        """ % {"tied_edges": renamed_attributes.render_tied_edges()}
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
    """Delete the inherited value and protected flag that a rename copied to an attribute on a branch.

    The attributes that still hold several values or flags after the delete are logged and left as they are.
    """

    name: str = "090_delete_copied_edges_of_renamed_attributes"
    description: str = "Delete the inherited value and protected flag that a rename copied to an attribute on a branch"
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
            delete_query = DeleteCopiedAttributeEdgesQuery(renamed_attributes=renamed_attributes)
            await delete_query.execute(db=db)
            deleted_edges = delete_query.get_deleted_edges()
            nb_deleted = sum(nb_edges for _, nb_edges in deleted_edges)
            console.log(f"Deleted {nb_deleted} copied value or protected flag edge(s) of renamed attributes.")
            for branch, nb_edges in deleted_edges:
                console.log(f"  branch {branch}: {nb_edges}")

            tied_query = TiedAttributeEdgesQuery(renamed_attributes=renamed_attributes)
            await tied_query.execute(db=db)
            tied_edges = tied_query.get_tied_edges()
            if tied_edges:
                console.log("Attributes that still hold several values or protected flags on one branch:")
            for tied in tied_edges:
                console.log(
                    f"  {tied.node_kind}.{tied.attribute_name}, branch {tied.branch}, {tied.edge_type}:"
                    f" {tied.nb_attributes}"
                )
        # reported through the result so the runner prints it against this migration
        except Exception as exc:  # noqa: BLE001
            return MigrationResult(errors=[str(exc)])
        return MigrationResult(nbr_migrations_executed=nb_deleted)
