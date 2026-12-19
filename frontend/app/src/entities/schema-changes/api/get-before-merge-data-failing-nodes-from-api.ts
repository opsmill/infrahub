import { graphql, graphqlClient, type ResultOf } from "@/shared/api/graphql/client";
import type { BranchContextParams } from "@/shared/api/types";

const BEFORE_MERGE_DATA_FAILING_NODES = graphql(`
  query GetSchemaChangeBeforeMergeDataFailingNodes(
    $validationPosition: Int!
    $limit: Int!
    $offset: Int!
  ) {
    InfrahubSchemaChangeBeforeMergeResult {
      id
      data_validations(limit: 1, offset: $validationPosition) {
        edges {
          node {
            failing_nodes(limit: $limit, offset: $offset) {
              count
              hidden_count
              total
              edges {
                node {
                  id
                  kind
                  display_label
                  detail
                }
              }
            }
          }
        }
      }
    }
  }
`);

export type BeforeMergeDataFailingNodesResponse = ResultOf<typeof BEFORE_MERGE_DATA_FAILING_NODES>;

export interface GetBeforeMergeDataFailingNodesFromApiParams extends BranchContextParams {
  validationPosition: number;
  limit: number;
  offset: number;
}

export function getBeforeMergeDataFailingNodesFromApi({
  branchName,
  ...variables
}: GetBeforeMergeDataFailingNodesFromApiParams) {
  return graphqlClient.query({
    query: BEFORE_MERGE_DATA_FAILING_NODES,
    variables,
    context: {
      branch: branchName,
      // Failures render in place on the page.
      processErrorMessage: () => {},
    },
  });
}
