import { graphql, graphqlClient, type ResultOf } from "@/shared/api/graphql/client";

import {
  SCHEMA_CHANGE_MIGRATION_FIELDS,
  SCHEMA_CHANGE_OPERATION_FIELDS,
  SCHEMA_CHANGE_VALIDATION_FIELDS,
} from "@/entities/schema-changes/api/schema-change-fields-query";

const MERGE_APPLICATION = graphql(
  `
  query GetSchemaChangeMergeApplication(
    $sourceBranch: String!
    $stepsLimit: Int
    $stepsOffset: Int
    $migrationsLimit: Int
    $migrationsOffset: Int
    $validationsLimit: Int
    $validationsOffset: Int
    $failingNodesLimit: Int
  ) {
    InfrahubSchemaChangeMergeApplication(source_branch: $sourceBranch) {
      id
      status
      branch: target_branch
      source_branch
      at
      updated_at
      error
      steps(limit: $stepsLimit, offset: $stepsOffset) {
        count
        edges {
          node {
            id
            direction
            status
            error
            summary
            schema_change {
              id
              branch
              version
            }
            left_out_operations {
              reason
              operation {
                ...SchemaChangeOperationFields
              }
            }
            migrations(limit: $migrationsLimit, offset: $migrationsOffset) {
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
      final_validations(limit: $validationsLimit, offset: $validationsOffset) {
        count
        edges {
          node {
            ...SchemaChangeValidationFields
          }
        }
      }
    }
  }
`,
  [SCHEMA_CHANGE_MIGRATION_FIELDS, SCHEMA_CHANGE_OPERATION_FIELDS, SCHEMA_CHANGE_VALIDATION_FIELDS]
);

export type MergeApplicationResponse = ResultOf<typeof MERGE_APPLICATION>;

export interface GetMergeApplicationFromApiParams {
  /** The branch whose last merge into the default branch is read. */
  sourceBranch: string;
  stepsLimit: number;
  stepsOffset: number;
  migrationsLimit: number;
  migrationsOffset?: number;
  validationsLimit: number;
  validationsOffset?: number;
  failingNodesLimit: number;
}

/** The last merge of the branch into the default branch, whatever its status; the branch of the request does not change it. */
export function getMergeApplicationFromApi(variables: GetMergeApplicationFromApiParams) {
  return graphqlClient.query({
    query: MERGE_APPLICATION,
    variables,
    context: {
      // Failures render in place on the page.
      processErrorMessage: () => {},
    },
  });
}
