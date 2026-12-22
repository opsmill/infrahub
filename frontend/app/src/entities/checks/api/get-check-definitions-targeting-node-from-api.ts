import { graphql, graphqlClient, type VariablesOf } from "@/shared/api/graphql/client";
import type { ContextParams } from "@/shared/api/types";

const GET_CHECK_DEFINITIONS_TARGETING_NODE = graphql(`
  query GetCheckDefinitionsTargetingNode($nodeId: ID!) {
    CoreCheckDefinition {
      edges {
        node {
          __typename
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
      // The failed read is shown in place of the list, so an error toast would report it twice.
      processErrorMessage: () => {},
    },
  });
  return data.CoreCheckDefinition;
};
