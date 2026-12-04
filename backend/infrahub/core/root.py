from pydantic import Field

from infrahub.core.node.standard import STANDARD_NODE_EXCLUDED_ATTRS, StandardNode
from infrahub.core.query.standard_node import RootNodeCreateQuery, RootNodeUpdateQuery, StandardNodeQuery


class Root(StandardNode):
    graph_version: int = Field(0, description="Internal Version of the graph.")
    default_branch: str = Field(..., description="The name of the default branch")
    evaluation_started_at: str | None = Field(
        None,
        description="Time of the first start of an evaluation, recorded by a replacing license service; never written by a save.",
    )

    _query: type[StandardNodeQuery] = RootNodeCreateQuery
    _update_query: type[StandardNodeQuery] = RootNodeUpdateQuery
    _exclude_attrs: list[str] = [*STANDARD_NODE_EXCLUDED_ATTRS, "evaluation_started_at"]
