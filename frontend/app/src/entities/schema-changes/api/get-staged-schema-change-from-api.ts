import { graphql, graphqlClient, type ResultOf } from "@/shared/api/graphql/client";
import type { BranchContextParams } from "@/shared/api/types";

const STAGED_APPLY_FIELDS = graphql(`
  fragment StagedApplyFields on InfrahubSchemaChangeStep @_unmask {
    application {
      type
      status
      at
      updated_at
      error
    }
  }
`);

const STAGED_SCHEMA_CHANGE = graphql(
  `
  query GetStagedSchemaChange($stepsLimit: Int) {
    InfrahubSchemaChange(status: [STAGED], limit: 1) {
      edges {
        node {
          id
          name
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
            count
            edges {
              node {
                ...StagedApplyFields
              }
            }
          }
        }
      }
    }
  }
`,
  [STAGED_APPLY_FIELDS]
);

const STAGED_APPLIES = graphql(
  `
  query GetStagedSchemaChangeApplies($schemaChangeId: String!, $limit: Int, $offset: Int) {
    InfrahubSchemaChange(ids: [$schemaChangeId], limit: 1) {
      edges {
        node {
          id
          steps(limit: $limit, offset: $offset) {
            count
            edges {
              node {
                ...StagedApplyFields
              }
            }
          }
        }
      }
    }
  }
`,
  [STAGED_APPLY_FIELDS]
);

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

export interface GetStagedAppliesFromApiParams extends BranchContextParams {
  schemaChangeId: string;
  limit: number;
  offset: number;
}

/** One page of the steps of the staged schema change, each with the apply that holds it. */
export function getStagedAppliesFromApi({
  branchName,
  ...variables
}: GetStagedAppliesFromApiParams) {
  return graphqlClient.query({
    query: STAGED_APPLIES,
    variables,
    context: {
      branch: branchName,
      processErrorMessage: () => {},
    },
  });
}
