from infrahub.core.node import Node
from infrahub.database import InfrahubDatabase
from infrahub.graphql.field_prefetch.aggregated import AggregatedFieldPrefetcher

from ..loaders.hierarchy import HierarchyDataLoader, QueryHierarchyParams


class HierarchyResolver:
    """Hold, for one request, a loader of ancestors or descendants for each set of query parameters."""

    def __init__(self, field_prefetcher: AggregatedFieldPrefetcher) -> None:
        self.field_prefetcher = field_prefetcher
        self._data_loader_instances: dict[QueryHierarchyParams, HierarchyDataLoader] = {}

    async def load(self, db: InfrahubDatabase, node_id: str, query_params: QueryHierarchyParams) -> list[Node]:
        """Return the ancestors or the descendants of the node, read together with those of the other nodes of the request."""
        loader = self._data_loader_instances.get(query_params)
        if loader is None:
            loader = HierarchyDataLoader(db=db, query_params=query_params, field_prefetcher=self.field_prefetcher)
            self._data_loader_instances[query_params] = loader
        return await loader.load(key=node_id)
