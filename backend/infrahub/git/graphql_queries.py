from typing import Any, ClassVar

from infrahub_sdk.graphql import Query
from pydantic import BaseModel

from infrahub.git.models import GitRepoNode

STORED_USER_CHECK_BY_NAME_FIELD = """
  by_name: CoreStandardCheck(
    validator__ids: [$validator_id], name__value: $name, check_instance_id__isnull: true, kind__value: "CheckDefinition"
  ) {
    edges {
      node {
        id
      }
    }
  }
"""

STORED_USER_CHECK_BY_NAME_QUERY = (
    "query StoredUserCheck($validator_id: ID!, $name: String!) {" + STORED_USER_CHECK_BY_NAME_FIELD + "}"
)

STORED_USER_CHECK_QUERY = (
    """query StoredUserCheck($validator_id: ID!, $check_instance_id: String!, $name: String!) {
  by_check_instance: CoreStandardCheck(
    validator__ids: [$validator_id], check_instance_id__value: $check_instance_id, kind__value: "CheckDefinition"
  ) {
    edges {
      node {
        id
      }
    }
  }
"""
    + STORED_USER_CHECK_BY_NAME_FIELD
    + "}"
)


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
    """Look up the check that a user check stored in its validator.

    A check that belongs to the check instance wins; otherwise the lookup falls back to a check with the same name
    that belongs to no check instance, so a check stored before check instances existed is updated instead of
    duplicated, and a check of another member with the same display label is never taken over.
    The name is a member's display label, so it is bound as a variable: `convert_to_graphql_as_string` in
    infrahub-sdk 1.15 and later writes an inline filter value that starts with `$` as a variable reference.
    """

    validator_id: str
    name: str
    check_instance_id: str | None = None

    def render_query(self) -> str:
        if self.check_instance_id is None:
            return STORED_USER_CHECK_BY_NAME_QUERY
        return STORED_USER_CHECK_QUERY

    def variables(self) -> dict[str, str]:
        variables = {"validator_id": self.validator_id, "name": self.name}
        if self.check_instance_id is not None:
            variables["check_instance_id"] = self.check_instance_id
        return variables

    def parse_response(self, response: dict[str, Any]) -> str | None:
        for alias in ("by_check_instance", "by_name"):
            edges = (response.get(alias) or {}).get("edges") or []
            if edges:
                return edges[0]["node"]["id"]
        return None
