import { graphql, graphqlClient, type VariablesOf } from "@/shared/api/graphql/client";
import type { ContextParams } from "@/shared/api/types";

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

export interface GetCheckDefinitionsTargetingNodeFromApiParams
  extends ContextParams,
    VariablesOf<typeof GET_CHECK_DEFINITIONS_TARGETING_NODE> {}

export const getCheckDefinitionsTargetingNodeFromApi = async ({
  nodeId,
  branchName,
  atDate,
}: GetCheckDefinitionsTargetingNodeFromApiParams) => {
  const { data } = await graphqlClient.query({
    query: GET_CHECK_DEFINITIONS_TARGETING_NODE,
    variables: { nodeId },
    context: {
      branch: branchName,
      date: atDate,
      // A failed read only means no check can be offered, which is not worth an error toast.
      processErrorMessage: () => {},
    },
  });
  return data.CoreCheckDefinition;
};
