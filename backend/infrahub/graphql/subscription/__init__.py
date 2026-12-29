from __future__ import annotations

from typing import TYPE_CHECKING, Any

from graphene import Field, Int, ObjectType, String
from graphene.types.generic import GenericScalar

from .graphql_query import resolver_graphql_query

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from graphql import GraphQLResolveInfo

GraphQLQuerySubscription = Field(
    GenericScalar(),
    name=String(),
    params=GenericScalar(required=False),
    interval=Int(required=False),
)


class InfrahubBaseSubscription(ObjectType):
    query = GraphQLQuerySubscription

    class Meta:
        name = "Subscription"

    @classmethod
    async def subscribe_query(
        cls,
        parent: dict,
        info: GraphQLResolveInfo,
        name: str,
        params: dict[str, Any] | None = None,
        interval: int | None = 10,
    ) -> AsyncGenerator[dict[str, Any]]:
        if not interval:
            interval = 10
        async for result in resolver_graphql_query(
            parent=parent, info=info, name=name, params=params, interval=interval
        ):
            yield result
