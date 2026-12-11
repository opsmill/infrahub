from __future__ import annotations

from typing import Any

from infrahub import config
from infrahub.core.branch.enums import TERMINAL_BRANCH_STATUSES
from infrahub.core.constants import GLOBAL_BRANCH_NAME, InfrahubKind
from infrahub.core.constants.database import DatabaseEdgeType
from infrahub.core.ownership.report import OPEN_ATTRIBUTE_EDGE_FILTER
from infrahub.core.query import Query, QueryType


class HideReplacedBranchAttributeOwnersQuery(Query):
    """Hide the attribute owners that a branch replaced before attributes could have several owners.

    An owner write on a branch left the owner edge of the parent branch active, because a read took only the newest
    owner edge. A read that takes every active owner edge returns both owners. So each replaced owner gets a
    `deleted` edge on the branch, at the time of the first edge of the branch to another owner, so that a read at a
    time between two owner writes of the branch returns one owner. This includes an owner edge that the parent
    branch closed after the start of the branch, because the branch still reads it. It also includes an owner that
    the parent branch added after the start of the branch, which the branch does not read: the merge then closes
    that owner, so the merge keeps the single owner of the branch, as the merge of an earlier release did. A
    repository is left out, because the upgrade closes its owner edges.

    The default branch does the same for a branch-local attribute of a branch-agnostic node: the create wrote its
    edges on the global branch, and a later write wrote them on the default branch.

    An attribute also had a single source, with the same branch writes, so the query for the sources does the same
    for them. A repository that is a source is not left out, because the upgrade keeps it.

    The writes are batched, so this query cannot run inside an explicit transaction. A second run finds no owner to
    hide, because each `deleted` edge is an open edge of the branch to the replaced owner.
    """

    name = "migration_085_hide_replaced_branch_attribute_owners"
    type = QueryType.WRITE
    insert_return = False
    insert_limit = False
    edge_type = DatabaseEdgeType.HAS_OWNER.value
    excluded_labels: tuple[str, ...] = (InfrahubKind.GENERICREPOSITORY,)

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.params["user_id"] = self.user_id
        self.params["batch_size"] = config.SETTINGS.database.query_size_limit
        # A merged branch or a branch that is being deleted is not read again.
        self.params["terminal_statuses"] = [status.value for status in TERMINAL_BRANCH_STATUSES]
        self.params["excluded_labels"] = list(self.excluded_labels)
        self.params["global_branch_name"] = GLOBAL_BRANCH_NAME
        query = """
MATCH (a:Attribute)-[branch_edge:%(edge_type)s]->(branch_owner:Node)
WHERE branch_edge.status = "active" AND branch_edge.to IS NULL
AND (
    branch_edge.branch_level > 1
    OR (a.branch_support = "local" AND branch_edge.branch <> $global_branch_name)
)
MATCH (b:Branch {name: branch_edge.branch})
WHERE NOT b.status IN $terminal_statuses
MATCH (a)-[parent_edge:%(edge_type)s]->(replaced_owner:Node)
WHERE parent_edge.status = "active"
AND (
    (
        parent_edge.branch_level < branch_edge.branch_level
        // the branch reads the parent branch at the time of its start, so it still reads an edge that was closed later
        AND (parent_edge.to IS NULL OR parent_edge.to > b.branched_from)
    )
    // the default branch reads the global branch at the current time
    OR (branch_edge.branch_level = 1 AND parent_edge.branch = $global_branch_name AND parent_edge.to IS NULL)
)
AND replaced_owner <> branch_owner
AND NOT any(label IN labels(replaced_owner) WHERE label IN $excluded_labels)
AND NOT EXISTS {
    MATCH (a)-[own_edge:%(edge_type)s]->(replaced_owner)
    WHERE own_edge.branch = branch_edge.branch AND own_edge.to IS NULL
}
MATCH (a)-[written_edge:%(edge_type)s {branch: branch_edge.branch, status: "active"}]->(written_owner:Node)
WHERE written_owner <> replaced_owner
WITH a, replaced_owner, branch_edge.branch AS branch, branch_edge.branch_level AS branch_level,
    min(CASE WHEN parent_edge.from > written_edge.from THEN parent_edge.from ELSE written_edge.from END) AS hidden_at
CALL (a, replaced_owner, branch, branch_level, hidden_at) {
    CREATE (a)-[:%(edge_type)s {
        branch: branch, branch_level: branch_level, status: "deleted", from: hidden_at, from_user_id: $user_id
    }]->(replaced_owner)
} IN TRANSACTIONS OF $batch_size ROWS
        """ % {"edge_type": self.edge_type}
        self.add_to_query(query)


class HideReplacedBranchAttributeSourcesQuery(HideReplacedBranchAttributeOwnersQuery):
    name = "migration_085_hide_replaced_branch_attribute_sources"
    edge_type = DatabaseEdgeType.HAS_SOURCE.value
    excluded_labels = ()


class CloseRepositoryOwnerEdgesQuery(Query):
    """Close the open owner edges from attributes to repositories, on every branch, and count them by repository.

    It closes only the edges that the report before the close lists: each edge of a branch, and the other edges
    of an attribute with an open `HAS_ATTRIBUTE` edge. A branch reads the attribute of a node that the default branch
    deleted after the start of the branch, so the close does not check the `HAS_ATTRIBUTE` edge of a branch edge.
    Each edge keeps its `from` time and gets a `to` time, so a read at an earlier time still returns the repository.
    The writes are batched, so this query cannot run inside an explicit transaction. A second run finds no open
    edge.
    """

    name = "migration_085_close_repository_owner_edges"
    type = QueryType.WRITE
    insert_return = False
    insert_limit = False

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.params["at"] = self.at.to_string()
        self.params["user_id"] = self.user_id
        self.params["batch_size"] = config.SETTINGS.database.query_size_limit
        query = """
MATCH (a:Attribute)-[r:HAS_OWNER]->(repository:%(repository_label)s)
WHERE r.status = "active" AND r.to IS NULL
AND (
    r.branch_level > 1
    OR EXISTS {
        MATCH (:Node)-[ha:HAS_ATTRIBUTE]->(a)
        WHERE %(open_attribute_edge)s
    }
)
CALL (r) {
    SET r.to = $at, r.to_user_id = $user_id
} IN TRANSACTIONS OF $batch_size ROWS
RETURN repository.uuid AS repository_id, repository.kind AS repository_kind, count(r) AS nb_edges
ORDER BY repository_id
        """ % {"repository_label": InfrahubKind.GENERICREPOSITORY, "open_attribute_edge": OPEN_ATTRIBUTE_EDGE_FILTER}
        self.add_to_query(query)
        self.return_labels = ["repository_id", "repository_kind", "nb_edges"]

    def get_closed_edges(self) -> list[tuple[str, str, int]]:
        """Return the ID, the kind and the number of closed edges of each repository."""
        return [
            (
                result.get_as_type("repository_id", str),
                result.get_as_type("repository_kind", str),
                result.get_as_type("nb_edges", int),
            )
            for result in self.get_results()
        ]


class HideRepositoryOwnersOnBranchesQuery(Query):
    """Hide, on each branch, the closed owner edges from attributes to repositories that the branch still reads.

    A branch reads the edges of its origin branch at the time of its start, so a `to` time after that start does
    not hide the edge. Each such edge gets a `deleted` edge on the branch at the time of the upgrade, so a read at
    an earlier time still returns the repository. The writes are batched, so this query cannot run inside an
    explicit transaction. A second run finds each `deleted` edge and adds none.
    """

    name = "migration_085_hide_repository_owners_on_branches"
    type = QueryType.WRITE
    insert_return = False
    insert_limit = False

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.params["at"] = self.at.to_string()
        self.params["user_id"] = self.user_id
        self.params["batch_size"] = config.SETTINGS.database.query_size_limit
        # A merged branch or a branch that is being deleted is not read again.
        self.params["terminal_statuses"] = [status.value for status in TERMINAL_BRANCH_STATUSES]
        query = """
MATCH (b:Branch)
WHERE b.hierarchy_level > 1 AND NOT b.status IN $terminal_statuses
MATCH (a:Attribute)-[r:HAS_OWNER]->(repository:%(repository_label)s)
WHERE r.branch = b.origin_branch AND r.status = "active"
AND r.from <= b.branched_from AND r.to > b.branched_from
AND NOT EXISTS {
    MATCH (a)-[hidden:HAS_OWNER {branch: b.name, status: "deleted"}]->(repository)
    WHERE hidden.to IS NULL
}
WITH DISTINCT a, repository, b
CALL (a, repository, b) {
    CREATE (a)-[:HAS_OWNER {
        branch: b.name, branch_level: b.hierarchy_level, status: "deleted", from: $at, from_user_id: $user_id
    }]->(repository)
} IN TRANSACTIONS OF $batch_size ROWS
        """ % {"repository_label": InfrahubKind.GENERICREPOSITORY}
        self.add_to_query(query)


class HideGlobalRepositoryOwnersQuery(Query):
    """Hide the closed global owner edges from attributes to repositories that a branch still reads.

    A branch reads the global edges at the time of its start also, so a `to` time after that start does not hide
    the edge. Each such edge gets a `deleted` edge on the global branch at the time of the upgrade, as a write of
    owners on the global branch does. A read at an earlier time still returns the repository. The writes are
    batched, so this query cannot run inside an explicit transaction. A second run finds each `deleted` edge and
    adds none.
    """

    name = "migration_085_hide_global_repository_owners"
    type = QueryType.WRITE
    insert_return = False
    insert_limit = False

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.params["at"] = self.at.to_string()
        self.params["user_id"] = self.user_id
        self.params["batch_size"] = config.SETTINGS.database.query_size_limit
        self.params["global_branch_name"] = GLOBAL_BRANCH_NAME
        query = """
MATCH (a:Attribute)-[r:HAS_OWNER {branch: $global_branch_name, status: "active"}]->(repository:%(repository_label)s)
WHERE r.to IS NOT NULL
AND EXISTS {
    MATCH (b:Branch)
    WHERE b.hierarchy_level > 1 AND r.from <= b.branched_from AND r.to > b.branched_from
}
AND NOT EXISTS {
    MATCH (a)-[hidden:HAS_OWNER {branch: $global_branch_name, status: "deleted"}]->(repository)
    WHERE hidden.from >= r.to
}
WITH DISTINCT a, repository
CALL (a, repository) {
    CREATE (a)-[:HAS_OWNER {
        branch: $global_branch_name, branch_level: 1, status: "deleted", from: $at, from_user_id: $user_id
    }]->(repository)
} IN TRANSACTIONS OF $batch_size ROWS
        """ % {"repository_label": InfrahubKind.GENERICREPOSITORY}
        self.add_to_query(query)


class CloseLinkOwnerEdgesQuery(Query):
    """Close the open owner edges from links, on every branch, and count them by relationship identifier and branch.

    Each edge keeps its `from` time and gets a `to` time, so a read at an earlier time still returns the owner. The
    writes are batched, so this query cannot run inside an explicit transaction. A second run finds no open edge.
    """

    name = "migration_085_close_link_owner_edges"
    type = QueryType.WRITE
    insert_return = False
    insert_limit = False

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.params["at"] = self.at.to_string()
        self.params["user_id"] = self.user_id
        self.params["batch_size"] = config.SETTINGS.database.query_size_limit
        query = """
MATCH (link:Relationship)-[r:HAS_OWNER]->()
WHERE r.status = "active" AND r.to IS NULL
CALL (r) {
    SET r.to = $at, r.to_user_id = $user_id
} IN TRANSACTIONS OF $batch_size ROWS
RETURN link.name AS identifier, r.branch AS branch, count(r) AS nb_edges
ORDER BY identifier, branch
        """
        self.add_to_query(query)
        self.return_labels = ["identifier", "branch", "nb_edges"]

    def get_closed_edges(self) -> list[tuple[str, str, int]]:
        """Return the relationship identifier, the branch and the number of closed edges of each group."""
        return [
            (
                result.get_as_type("identifier", str),
                result.get_as_type("branch", str),
                result.get_as_type("nb_edges", int),
            )
            for result in self.get_results()
        ]


class HideLinkOwnersOnBranchesQuery(Query):
    """Hide, on each branch, the closed owner edges from links that the branch still reads.

    A branch reads the edges of its origin branch at the time of its start, so a `to` time after that start does
    not hide the edge. Each such edge gets a `deleted` edge on the branch at the time of the upgrade, so a read at
    an earlier time still returns the owner. The writes are batched, so this query cannot run inside an explicit
    transaction. A second run finds each `deleted` edge and adds none.
    """

    name = "migration_085_hide_link_owners_on_branches"
    type = QueryType.WRITE
    insert_return = False
    insert_limit = False

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.params["at"] = self.at.to_string()
        self.params["user_id"] = self.user_id
        self.params["batch_size"] = config.SETTINGS.database.query_size_limit
        # A merged branch or a branch that is being deleted is not read again.
        self.params["terminal_statuses"] = [status.value for status in TERMINAL_BRANCH_STATUSES]
        query = """
MATCH (b:Branch)
WHERE b.hierarchy_level > 1 AND NOT b.status IN $terminal_statuses
MATCH (link:Relationship)-[r:HAS_OWNER]->(owner)
WHERE r.branch = b.origin_branch AND r.status = "active"
AND r.from <= b.branched_from AND r.to > b.branched_from
AND NOT EXISTS {
    MATCH (link)-[hidden:HAS_OWNER {branch: b.name, status: "deleted"}]->(owner)
    WHERE hidden.to IS NULL
}
WITH DISTINCT link, owner, b
CALL (link, owner, b) {
    CREATE (link)-[:HAS_OWNER {
        branch: b.name, branch_level: b.hierarchy_level, status: "deleted", from: $at, from_user_id: $user_id
    }]->(owner)
} IN TRANSACTIONS OF $batch_size ROWS
        """
        self.add_to_query(query)


class HideGlobalLinkOwnersQuery(Query):
    """Hide the closed global owner edges from links that a branch still reads.

    A branch reads the global edges at the time of its start also, so a `to` time after that start does not hide
    the edge. Each such edge gets a `deleted` edge on the global branch at the time of the upgrade. A read at an
    earlier time still returns the owner. The writes are batched, so this query cannot run inside an explicit
    transaction. A second run finds each `deleted` edge and adds none.
    """

    name = "migration_085_hide_global_link_owners"
    type = QueryType.WRITE
    insert_return = False
    insert_limit = False

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.params["at"] = self.at.to_string()
        self.params["user_id"] = self.user_id
        self.params["batch_size"] = config.SETTINGS.database.query_size_limit
        self.params["global_branch_name"] = GLOBAL_BRANCH_NAME
        query = """
MATCH (link:Relationship)-[r:HAS_OWNER {branch: $global_branch_name, status: "active"}]->(owner)
WHERE r.to IS NOT NULL
AND EXISTS {
    MATCH (b:Branch)
    WHERE b.hierarchy_level > 1 AND r.from <= b.branched_from AND r.to > b.branched_from
}
AND NOT EXISTS {
    MATCH (link)-[hidden:HAS_OWNER {branch: $global_branch_name, status: "deleted"}]->(owner)
    WHERE hidden.from >= r.to
}
WITH DISTINCT link, owner
CALL (link, owner) {
    CREATE (link)-[:HAS_OWNER {
        branch: $global_branch_name, branch_level: 1, status: "deleted", from: $at, from_user_id: $user_id
    }]->(owner)
} IN TRANSACTIONS OF $batch_size ROWS
        """
        self.add_to_query(query)
