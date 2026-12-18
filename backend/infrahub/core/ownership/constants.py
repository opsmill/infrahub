from infrahub.core.constants.database import DatabaseEdgeType

NO_OWNER_VERTEX_UUID = "no-owner"
MAX_INHERITANCE_DEPTH = 16
OWNERS_IDS_FILTER = "node_metadata__owners__ids"
OWNERS_ISNULL_FILTER = "node_metadata__owners__isnull"
SOURCES_IDS_FILTER = "node_metadata__sources__ids"
PROFILE_PRIORITY_ATTRIBUTE = "profile_priority"
HOLDER_LIST_EDGES = "|".join(
    edge_type.value
    for edge_type in (DatabaseEdgeType.HAS_OWNER, DatabaseEdgeType.HAS_OWNER_SOURCE, DatabaseEdgeType.HAS_SOURCE)
)
"""The edge types from a holder to its owners, to the template that it copies its owners from, and to its sources."""
LINEAGE_SET_EDGES = "|".join(
    edge_type.value for edge_type in (DatabaseEdgeType.HAS_LINEAGE_SET, DatabaseEdgeType.HAS_TARGET_LINEAGE_SET)
)
"""The edge types from a node to the `LineageSet` vertices of its relationships and of the owners that it gives."""
