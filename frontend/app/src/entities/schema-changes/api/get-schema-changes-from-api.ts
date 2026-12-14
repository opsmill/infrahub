import {
  graphql,
  graphqlClient,
  type ResultOf,
  type VariablesOf,
} from "@/shared/api/graphql/client";
import type { BranchContextParams } from "@/shared/api/types";

import { SCHEMA_CHANGE_OPERATION_FIELDS } from "@/entities/schema-changes/api/schema-change-fields-query";

const SCHEMA_CHANGES = graphql(
  `
  query GetSchemaChanges($limit: Int, $offset: Int) {
    InfrahubSchemaChange(limit: $limit, offset: $offset) {
      count
      edges {
        node {
          id
          name
          summary
          source
          status
          version
          applied_at
          created_at
          operations(limit: 1) {
            count
            edges {
              node {
                ...SchemaChangeOperationFields
              }
            }
          }
        }
      }
    }
  }
`,
  [SCHEMA_CHANGE_OPERATION_FIELDS]
);

export type SchemaChangesResponse = ResultOf<typeof SCHEMA_CHANGES>;

export interface GetSchemaChangesFromApiParams
  extends BranchContextParams,
    VariablesOf<typeof SCHEMA_CHANGES> {}

export function getSchemaChangesFromApi({
  branchName,
  limit,
  offset,
}: GetSchemaChangesFromApiParams) {
  return graphqlClient.query({
    query: SCHEMA_CHANGES,
    variables: { limit, offset },
    context: {
      branch: branchName,
      // Failures render in place on the page.
      processErrorMessage: () => {},
    },
  });
}
