import { graphql, graphqlClient, type VariablesOf } from "@/shared/api/graphql/client";
import type { ContextParams } from "@/shared/api/types";

import type { TargetingDefinitionKind } from "@/entities/groups/domain/model/node-targeting-definition";

const GET_GENERATOR_DEFINITIONS_FOR_NODE = graphql(`
  query GetGeneratorDefinitionsForNode($nodeId: ID!) {
    CoreGeneratorDefinition {
      edges {
        node {
          id
          display_label
          targets {
            node {
              id
              display_label
              members(ids: [$nodeId]) {
                count
              }
            }
          }
        }
      }
    }
  }
`);

const GET_CHECK_DEFINITIONS_TARGETING_NODE = graphql(`
  query GetCheckDefinitionsTargetingNode($nodeId: ID!) {
    CoreCheckDefinition {
      edges {
        node {
          id
          display_label
          targets {
            node {
              id
              display_label
              members(ids: [$nodeId]) {
                count
              }
            }
          }
        }
      }
    }
  }
`);

export interface GetDefinitionsTargetingNodeFromApiParams
  extends ContextParams,
    VariablesOf<typeof GET_GENERATOR_DEFINITIONS_FOR_NODE> {
  definitionKind: TargetingDefinitionKind;
}

export const getDefinitionsTargetingNodeFromApi = async ({
  definitionKind,
  nodeId,
  branchName,
  atDate,
}: GetDefinitionsTargetingNodeFromApiParams) => {
  const request = {
    variables: { nodeId },
    context: {
      branch: branchName,
      date: atDate,
      // A failed read only means no definition can be offered, which is not worth an error toast.
      processErrorMessage: () => {},
    },
  };

  switch (definitionKind) {
    case "CoreGeneratorDefinition": {
      const { data } = await graphqlClient.query({
        query: GET_GENERATOR_DEFINITIONS_FOR_NODE,
        ...request,
      });
      return data.CoreGeneratorDefinition;
    }
    case "CoreCheckDefinition": {
      const { data } = await graphqlClient.query({
        query: GET_CHECK_DEFINITIONS_TARGETING_NODE,
        ...request,
      });
      return data.CoreCheckDefinition;
    }
  }
};
