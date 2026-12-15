import { graphql, graphqlClient, type ResultOf } from "@/shared/api/graphql/client";
import type { BranchContextParams } from "@/shared/api/types";

const STAGED_SCHEMA_CHANGE = graphql(`
  query GetStagedSchemaChange($stepsLimit: Int) {
    InfrahubSchemaChange(status: [STAGED], limit: 1) {
      edges {
        node {
          id
          impact {
            status
            calculated_at
            out_of_date
            schema_error
            invalid_operations {
              position
            }
            steps(limit: $stepsLimit) {
              edges {
                node {
                  status
                }
              }
            }
          }
          steps(limit: $stepsLimit) {
            edges {
              node {
                application {
                  type
                  status
                  at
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

export type StagedSchemaChangeResponse = ResultOf<typeof STAGED_SCHEMA_CHANGE>;

export interface GetStagedSchemaChangeFromApiParams extends BranchContextParams {
  stepsLimit: number;
}

export function getStagedSchemaChangeFromApi({
  branchName,
  stepsLimit,
}: GetStagedSchemaChangeFromApiParams) {
  return graphqlClient.query({
    query: STAGED_SCHEMA_CHANGE,
    variables: { stepsLimit },
    context: {
      branch: branchName,
      // A banner that cannot load stays hidden, so it never stands in the way of the page.
      processErrorMessage: () => {},
    },
  });
}
