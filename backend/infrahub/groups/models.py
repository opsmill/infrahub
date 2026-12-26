from typing import Any

from pydantic import BaseModel, Field

from infrahub.workflows.utils import render_tags


class RequestGraphQLQueryGroupUpdate(BaseModel):
    """Sent to create or update a GraphQLQueryGroup associated with a given GraphQLQuery."""

    branch: str = Field(..., description="The branch to target")
    query_name: str = Field(..., description="The name of the GraphQLQuery that should be associated with the group")
    query_id: str = Field(..., description="The ID of the GraphQLQuery that should be associated with the group")
    related_node_ids: list[str] = Field(..., description="List of nodes related to the GraphQLQuery")
    subscribers: list[str] = Field(..., description="List of subscribers to add to the group")
    params: dict[str, Any] = Field(..., description="Params sent with the query")

    @property
    def flow_run_tags(self) -> list[str]:
        """Tags of the update's flow run: its branch, and its subscriber when there is exactly one."""
        nodes = self.subscribers if len(self.subscribers) == 1 else []
        return sorted(render_tags(branches=[self.branch], nodes=nodes, namespace=False))
