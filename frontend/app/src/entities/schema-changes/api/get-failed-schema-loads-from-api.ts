import { graphql, graphqlClient, type ResultOf } from "@/shared/api/graphql/client";
import type { BranchContextParams } from "@/shared/api/types";

const FAILED_SCHEMA_LOADS = graphql(`
  query GetFailedSchemaLoads($limit: Int!, $offset: Int!) {
    InfrahubSchemaChange(status: [FAILED], limit: $limit, offset: $offset) {
      count
      edges {
        node {
          id
          created_at
          steps(limit: 1) {
            edges {
              node {
                error
                application {
                  error
                }
              }
            }
          }
        }
      }
    }
  }
`);

export type FailedSchemaLoadsResponse = ResultOf<typeof FAILED_SCHEMA_LOADS>;

export function getFailedSchemaLoadsFromApi({
  branchName,
  limit,
  offset,
}: BranchContextParams & { limit: number; offset: number }) {
  return graphqlClient.query({
    query: FAILED_SCHEMA_LOADS,
    variables: { limit, offset },
    context: { branch: branchName, processErrorMessage: () => {} },
  });
}
