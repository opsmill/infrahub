import {
  graphql,
  graphqlClient,
  type ResultOf,
  type VariablesOf,
} from "@/shared/api/graphql/client";
import type { BranchContextParams } from "@/shared/api/types";

import { SCHEMA_CHANGE_OPERATION_FIELDS } from "@/entities/schema-changes/api/schema-change-fields-query";

const SCHEMA_CHANGE_OPERATIONS = graphql(
  `
  query GetSchemaChangeOperations(
    $schemaChangeId: String!
    $limit: Int
    $offset: Int
    $migrationStatusesLimit: Int
    $migrationStatusesOffset: Int
  ) {
    InfrahubSchemaChange(ids: [$schemaChangeId], limit: 1) {
      edges {
        node {
          id
          operations(limit: $limit, offset: $offset) {
            count
            edges {
              node {
                ...SchemaChangeOperationFields
                migrations(limit: $migrationStatusesLimit, offset: $migrationStatusesOffset) {
                  count
                  edges {
                    node {
                      status
                      migration_name
                      kind_counts {
                        kind
                        node_count
                        deleted_count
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
`,
  [SCHEMA_CHANGE_OPERATION_FIELDS]
);

export type SchemaChangeOperationsResponse = ResultOf<typeof SCHEMA_CHANGE_OPERATIONS>;

export interface GetSchemaChangeOperationsFromApiParams
  extends BranchContextParams,
    VariablesOf<typeof SCHEMA_CHANGE_OPERATIONS> {}

export function getSchemaChangeOperationsFromApi({
  branchName,
  ...variables
}: GetSchemaChangeOperationsFromApiParams) {
  return graphqlClient.query({
    query: SCHEMA_CHANGE_OPERATIONS,
    variables,
    context: {
      branch: branchName,
      // Failures render in place on the page.
      processErrorMessage: () => {},
    },
  });
}
