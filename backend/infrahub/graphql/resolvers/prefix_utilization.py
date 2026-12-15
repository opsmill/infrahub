"""Resolver of the `utilization` field of IP prefixes."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from infrahub.core.constants import InfrahubKind
from infrahub.database import retry_db_transaction
from infrahub.exceptions import NodeNotFoundError
from infrahub.graphql.constants import KIND_GRAPHQL_FIELD_NAME
from infrahub.graphql.loaders.prefix_utilization import PrefixUtilizationDataLoader

if TYPE_CHECKING:
    from graphql import GraphQLResolveInfo

    from infrahub.core.ipam.utilization_reader import PrefixUtilizationReader
    from infrahub.graphql.initialization import GraphqlContext


class PrefixUtilizationResolver:
    """Hold, for one request, a loader of IP prefix utilization for each branch and time the request reads at.

    A mutation moves the time of the request past its own changes, so the loader is chosen when the field
    resolves rather than when the request starts.
    """

    def __init__(self, reader: PrefixUtilizationReader) -> None:
        self.reader = reader
        self._data_loader_instances: dict[tuple[str, str | None], PrefixUtilizationDataLoader] = {}

    async def resolve(self, parent: dict[str, Any], info: GraphQLResolveInfo) -> dict[str, Any] | None:
        """Return the utilization of the prefix in `parent`, computed together with the other prefixes of the pass.

        Raises:
            NodeNotFoundError: When the prefix does not exist on the branch at the time of the request.

        """
        if parent.get(KIND_GRAPHQL_FIELD_NAME) == InfrahubKind.IPPREFIXAVAILABLE:
            # An available prefix is built for the response and never stored, so it keeps its rendered value.
            return parent.get("utilization")

        graphql_context: GraphqlContext = info.context
        branch = graphql_context.branch
        at = graphql_context.at
        key = (branch.name, at.to_string() if at is not None else None)
        loader = self._data_loader_instances.get(key)
        if loader is None:
            loader = PrefixUtilizationDataLoader(reader=self.reader, branch=branch, at=at)
            self._data_loader_instances[key] = loader
        utilization = await loader.load(key=parent["id"])
        if utilization is None:
            raise NodeNotFoundError(node_type=InfrahubKind.IPPREFIX, identifier=parent["id"], branch_name=branch.name)
        return {"value": int(utilization)}


@retry_db_transaction(name="prefix_utilization_resolver")
async def prefix_utilization_resolver(parent: dict[str, Any], info: GraphQLResolveInfo) -> dict[str, Any] | None:
    graphql_context: GraphqlContext = info.context
    return await graphql_context.prefix_utilization_resolver.resolve(parent=parent, info=info)
