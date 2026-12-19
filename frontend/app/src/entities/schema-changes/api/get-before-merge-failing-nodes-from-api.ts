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

export interface BeforeMergeFailingNodesPageParams extends BranchContextParams {
  validationPosition: number;
  limit: number;
  offset: number;
}

export function getBeforeMergeDataFailingNodesFromApi({
  branchName,
  ...variables
}: BeforeMergeFailingNodesPageParams) {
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

export interface GetBeforeMergeFailingNodesFromApiParams extends BeforeMergeFailingNodesPageParams {
  stepPosition: number;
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
