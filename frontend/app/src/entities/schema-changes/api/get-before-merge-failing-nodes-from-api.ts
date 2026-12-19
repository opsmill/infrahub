import { graphql, graphqlClient, type ResultOf } from "@/shared/api/graphql/client";
import type { BranchContextParams } from "@/shared/api/types";

const BEFORE_MERGE_FAILING_NODES = graphql(`
  query GetSchemaChangeBeforeMergeFailingNodes(
    $stepPosition: Int!
    $validationPosition: Int!
    $limit: Int!
    $offset: Int!
  ) {
    InfrahubSchemaChangeBeforeMergeResult {
      id
      steps(limit: 1, offset: $stepPosition) {
        edges {
          node {
            validations(limit: 1, offset: $validationPosition) {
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
      }
    }
  }
`);

export type BeforeMergeFailingNodesResponse = ResultOf<typeof BEFORE_MERGE_FAILING_NODES>;

export interface GetBeforeMergeFailingNodesFromApiParams extends BranchContextParams {
  stepPosition: number;
  validationPosition: number;
  limit: number;
  offset: number;
}

export function getBeforeMergeFailingNodesFromApi({
  branchName,
  ...variables
}: GetBeforeMergeFailingNodesFromApiParams) {
  return graphqlClient.query({
    query: BEFORE_MERGE_FAILING_NODES,
    variables,
    context: {
      branch: branchName,
      // Failures render in place on the page.
      processErrorMessage: () => {},
    },
  });
}
