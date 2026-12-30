import {
  graphql,
  graphqlClient,
  type ResultOf,
  type VariablesOf,
} from "@/shared/api/graphql/client";
import type { BranchContextParams } from "@/shared/api/types";

import { SCHEMA_CHANGE_MIGRATION_FIELDS } from "@/entities/schema-changes/api/schema-change-fields-query";

const SCHEMA_CHANGE_STEP_MIGRATIONS = graphql(
  `
  query GetSchemaChangeStepMigrations(
    $schemaChangeId: String!
    $stepOffset: Int!
    $limit: Int
    $offset: Int
  ) {
    InfrahubSchemaChange(ids: [$schemaChangeId], limit: 1) {
      edges {
        node {
          id
          steps(limit: 1, offset: $stepOffset) {
            edges {
              node {
                id
                migrations(limit: $limit, offset: $offset) {
                  count
                  edges {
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

export type SchemaChangeStepMigrationsResponse = ResultOf<typeof SCHEMA_CHANGE_STEP_MIGRATIONS>;

export interface GetSchemaChangeStepMigrationsFromApiParams
  extends BranchContextParams,
    VariablesOf<typeof SCHEMA_CHANGE_STEP_MIGRATIONS> {}

export function getSchemaChangeStepMigrationsFromApi({
  branchName,
  ...variables
}: GetSchemaChangeStepMigrationsFromApiParams) {
  return graphqlClient.query({
    query: SCHEMA_CHANGE_STEP_MIGRATIONS,
    variables,
    context: {
      branch: branchName,
      // Failures render in place on the page.
      processErrorMessage: () => {},
    },
  });
}

const APPLY_PROGRESS = graphql(
  `
  query GetStagedApplyProgress(
    $schemaChangeId: String!
    $stepOffset: Int!
    $limit: Int
    $offset: Int
  ) {
    InfrahubSchemaChange(ids: [$schemaChangeId], limit: 1) {
      edges {
        node {
          id
          steps(limit: 1, offset: $stepOffset) {
            edges {
              node {
                id
                migrations(limit: $limit, offset: $offset) {
                  count
                  edges {
                    node {
                      status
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
`
);

export function getStagedApplyProgressFromApi({
  branchName,
  ...variables
}: BranchContextParams & VariablesOf<typeof APPLY_PROGRESS>) {
  return graphqlClient.query({
    query: APPLY_PROGRESS,
    variables,
    context: { branch: branchName, processErrorMessage: () => {} },
  });
}
