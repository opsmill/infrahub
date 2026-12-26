import {
  graphql,
  graphqlClient,
  type ResultOf,
  type VariablesOf,
} from "@/shared/api/graphql/client";
import type { BranchContextParams } from "@/shared/api/types";

import { SCHEMA_CHANGE_MIGRATION_FIELDS } from "@/entities/schema-changes/api/schema-change-fields-query";

const SCHEMA_CHANGE_OPERATION_MIGRATIONS = graphql(
  `
  query GetSchemaChangeOperationMigrations(
    $schemaChangeId: String!
    $operationOffset: Int!
    $limit: Int
    $offset: Int
  ) {
    InfrahubSchemaChange(ids: [$schemaChangeId], limit: 1) {
      edges {
        node {
          id
          operations(limit: 1, offset: $operationOffset) {
            edges {
              node {
                position
                migrations(limit: $limit, offset: $offset) {
                  count
                  edges {
                    cause
                    node {
                      ...SchemaChangeMigrationFields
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
  [SCHEMA_CHANGE_MIGRATION_FIELDS]
);

export type SchemaChangeOperationMigrationsResponse = ResultOf<
  typeof SCHEMA_CHANGE_OPERATION_MIGRATIONS
>;

export interface GetSchemaChangeOperationMigrationsFromApiParams
  extends BranchContextParams,
    VariablesOf<typeof SCHEMA_CHANGE_OPERATION_MIGRATIONS> {}

export function getSchemaChangeOperationMigrationsFromApi({
  branchName,
  ...variables
}: GetSchemaChangeOperationMigrationsFromApiParams) {
  return graphqlClient.query({
    query: SCHEMA_CHANGE_OPERATION_MIGRATIONS,
    variables,
    context: {
      branch: branchName,
      // Failures render in place on the page.
      processErrorMessage: () => {},
    },
  });
}
