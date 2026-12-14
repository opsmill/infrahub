from __future__ import annotations

from string import Template
from typing import Any

from infrahub.checks.models import CheckDefinitionModel, QuerylessCheckDefinition
from infrahub.core.constants import InfrahubKind
from infrahub.message_bus.types import ProposedChangeArtifactDefinition

GATHER_ARTIFACT_DEFINITIONS = """
query GatherArtifactDefinitions {
  CoreArtifactDefinition {
    edges {
      node {
        id
        name {
          value
        }
        artifact_name {
          value
        }
        content_type {
            value
        }
        fingerprint {
            value
        }
        targets {
          node {
            id
          }
        }
        transformation {
          node {
            __typename
            timeout {
                value
            }
            dependencies {
              value
            }
            dependencies_complete {
              value
            }
            query {
              node {
                id
                name {
                  value
                }
                query {
                  value
                }
              }
            }
            ... on CoreTransformJinja2 {
              template_path {
                value
              }
            }
            ... on CoreTransformPython {
              class_name {
                value
              }
              file_path {
                value
              }
              convert_query_response {
                value
              }
            }
            repository {
              node {
                id
              }
            }
          }
        }
      }
    }
  }
}
"""


def parse_artifact_definitions(definitions: list[dict]) -> list[ProposedChangeArtifactDefinition]:
    """This function assumes that definitions is a list of the edges.

    The edge should be of type CoreArtifactDefinition from the query
    * GATHER_ARTIFACT_DEFINITIONS
    """
    parsed = []
    for definition in definitions:
        transformation = definition["node"]["transformation"]["node"]
        artifact_definition = ProposedChangeArtifactDefinition(
            definition_id=definition["node"]["id"],
            definition_name=definition["node"]["name"]["value"],
            artifact_name=definition["node"]["artifact_name"]["value"],
            content_type=definition["node"]["content_type"]["value"],
            timeout=transformation["timeout"]["value"],
            query_name=transformation["query"]["node"]["name"]["value"],
            query_id=transformation["query"]["node"]["id"],
            query_payload=transformation["query"]["node"]["query"]["value"],
            repository_id=transformation["repository"]["node"]["id"],
            transform_kind=transformation["__typename"],
            dependencies=transformation["dependencies"]["value"],
            dependencies_complete=transformation["dependencies_complete"]["value"],
            fingerprint=definition["node"]["fingerprint"]["value"],
        )
        if artifact_definition.transform_kind == InfrahubKind.TRANSFORMJINJA2:
            artifact_definition.template_path = transformation["template_path"]["value"]
        elif artifact_definition.transform_kind == InfrahubKind.TRANSFORMPYTHON:
            artifact_definition.class_name = transformation["class_name"]["value"]
            artifact_definition.file_path = transformation["file_path"]["value"]
            artifact_definition.convert_query_response = transformation["convert_query_response"]["value"]

        parsed.append(artifact_definition)

    return parsed


_GATHER_CHECK_DEFINITIONS_TEMPLATE = Template("""
query GatherCheckDefinitions {
  CoreCheckDefinition {
    edges {
      node {
        id
        name {
          value
        }
        file_path {
          value
        }
        class_name {
          value
        }
        timeout {
          value
        }
        parameters {
          value
        }
        $closure_attributes
        targets {
          node {
            id
          }
        }
        repository {
          node {
            id
          }
        }
        query {
          node {
            id
            name {
              value
            }
            query {
              value
            }
          }
        }
      }
    }
  }
}
""")

_CHECK_DEFINITION_CLOSURE_ATTRIBUTES = """fingerprint {
          value
        }
        dependencies {
          value
        }
        dependencies_complete {
          value
        }"""

GATHER_CHECK_DEFINITIONS = _GATHER_CHECK_DEFINITIONS_TEMPLATE.substitute(
    closure_attributes=_CHECK_DEFINITION_CLOSURE_ATTRIBUTES
)
# The schema of a branch that is not rebased lacks the closure attributes, and querying them would fail.
GATHER_CHECK_DEFINITIONS_NOT_REBASED = _GATHER_CHECK_DEFINITIONS_TEMPLATE.substitute(closure_attributes="")


def _peer_id(relationship: dict[str, Any] | None) -> str | None:
    if not relationship or not relationship["node"]:
        return None
    return relationship["node"]["id"]


def _optional_value(node: dict[str, Any], attribute_name: str) -> Any:
    attribute = node.get(attribute_name)
    return None if attribute is None else attribute["value"]


def parse_check_definitions(
    definitions: list[dict[str, Any]],
) -> list[CheckDefinitionModel | QuerylessCheckDefinition]:
    """Parse the edges of either check definition query.

    A definition without a query gets the queryless model, and the closure attributes are None when the query left
    them out.
    """
    parsed: list[CheckDefinitionModel | QuerylessCheckDefinition] = []
    for definition in definitions:
        node = definition["node"]
        query = node["query"]["node"] if node["query"] else None
        if query is None:
            parsed.append(
                QuerylessCheckDefinition(
                    definition_id=node["id"],
                    definition_name=node["name"]["value"],
                    repository_id=node["repository"]["node"]["id"],
                    group_id=_peer_id(node["targets"]),
                )
            )
            continue
        parsed.append(
            CheckDefinitionModel(
                definition_id=node["id"],
                definition_name=node["name"]["value"],
                query_id=query["id"],
                query_name=query["name"]["value"],
                query_payload=query["query"]["value"],
                repository_id=node["repository"]["node"]["id"],
                group_id=_peer_id(node["targets"]),
                file_path=node["file_path"]["value"],
                class_name=node["class_name"]["value"],
                parameters=node["parameters"]["value"] or {},
                timeout=node["timeout"]["value"],
                fingerprint=_optional_value(node, "fingerprint"),
                dependencies=_optional_value(node, "dependencies"),
                dependencies_complete=_optional_value(node, "dependencies_complete"),
            )
        )
    return parsed


def selects_repository(
    *, repository_id: str | None, exclude_repository_ids: list[str] | None, include_repository_ids: list[str] | None
) -> bool:
    """Whether a run over every definition keeps a definition owned by this repository.

    An empty include list restricts nothing, so a run never skips a definition by accident.
    """
    if exclude_repository_ids and repository_id in exclude_repository_ids:
        return False
    return not include_repository_ids or repository_id in include_repository_ids
