import { graphql, graphqlClient } from "@/shared/api/graphql/client";
import type { BranchContextParams } from "@/shared/api/types";

const SCHEMA_CHANGE_OPERATION_COUNTS = graphql(`
  query GetSchemaChangeOperationCounts($ids: [String!], $limit: Int) {
    InfrahubSchemaChange(ids: $ids, limit: $limit) {
      edges {
        node {
          id
          operations(limit: 1) {
            count
          }
        }
      }
    }
  }
`);

export interface GetSchemaChangeOperationCountsFromApiParams extends BranchContextParams {
  schemaChangeIds: string[];
}

/** How many operations each of these schema changes of the branch holds; an ID of another branch returns nothing. */
export function getSchemaChangeOperationCountsFromApi({
  branchName,
  schemaChangeIds,
}: GetSchemaChangeOperationCountsFromApiParams) {
  return graphqlClient.query({
    query: SCHEMA_CHANGE_OPERATION_COUNTS,
    variables: { ids: schemaChangeIds, limit: schemaChangeIds.length },
    context: {
      branch: branchName,
      // Without the counts, the overview counts the operations that the check names.
      processErrorMessage: () => {},
    },
  });
}
