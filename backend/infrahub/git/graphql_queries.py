from typing import Any, ClassVar

from infrahub_sdk.graphql import Query
from pydantic import BaseModel

from infrahub.core.constants import InfrahubKind
from infrahub.git.models import GitRepoNode

STORED_USER_CHECK_QUERY = """query StoredUserCheck($validator_id: ID!, $check_instance_id: String!) {
  CoreStandardCheck(
    validator__ids: [$validator_id], check_instance_id__value: $check_instance_id, kind__value: "CheckDefinition"
  ) {
    edges {
      node {
        id
      }
    }
  }
}"""


class GitRepositoryNodeQuery(BaseModel):
    query_name: ClassVar[str] = "GitFetchRepositories"

    def render_query(self) -> str:
        query = Query(
            name=self.query_name,
            query={
                "CoreRepository": {
                    "edges": {
                        "node": {
                            "id": None,
                            "name": {"value": None},
                            "location": {"value": None},
                        }
                    }
                }
            },
        )
        return query.render()

    def parse_response(self, response: dict[str, Any]) -> list[GitRepoNode]:
        result: list[GitRepoNode] = []
        if kind_payload := response.get("CoreRepository"):
            for edge in kind_payload.get("edges", []):
                if node := edge.get("node"):
                    node_id = node.get("id")
                    name = (node.get("name") or {}).get("value")
                    location = (node.get("location") or {}).get("value")
                    if node_id and name and location:
                        result.append(GitRepoNode(id=node_id, name=name, location=location))
        return result


class StoredUserCheckQuery(BaseModel):
    """Look up the check that a user check stored in its validator for its check instance."""

    validator_id: str
    check_instance_id: str

    def render_query(self) -> str:
        return STORED_USER_CHECK_QUERY

    def variables(self) -> dict[str, str]:
        return {"validator_id": self.validator_id, "check_instance_id": self.check_instance_id}

    def parse_response(self, response: dict[str, Any]) -> str | None:
        edges = (response.get(InfrahubKind.STANDARDCHECK) or {}).get("edges") or []
        # The query has no order, so the lowest ID keeps every writer on the same result when an instance has several.
        return min(edge["node"]["id"] for edge in edges) if edges else None
