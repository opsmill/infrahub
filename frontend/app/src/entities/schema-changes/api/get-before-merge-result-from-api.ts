import { graphql, graphqlClient, type ResultOf } from "@/shared/api/graphql/client";
import type { BranchContextParams } from "@/shared/api/types";

import {
  SCHEMA_CHANGE_MIGRATION_FIELDS,
  SCHEMA_CHANGE_OPERATION_FIELDS,
  SCHEMA_CHANGE_VALIDATION_FIELDS,
} from "@/entities/schema-changes/api/schema-change-fields-query";

const BEFORE_MERGE_RESULT = graphql(
  `
  query GetSchemaChangeBeforeMergeResult(
    $stepsLimit: Int
    $stepsOffset: Int
    $migrationsLimit: Int
    $validationsLimit: Int
    $failingNodesLimit: Int
  ) {
    InfrahubSchemaChangeBeforeMergeResult {
      id
      status
      calculated_at
      out_of_date
      error
      refusals
      steps(limit: $stepsLimit, offset: $stepsOffset) {
        count
        edges {
          node {
            id
            position
            direction
            status
            error
            target_version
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
            migrations(limit: $migrationsLimit) {
              count
              edges {
                node {
                  ...SchemaChangeMigrationFields
                  causes {
                    cause
                    position
                  }
                }
              }
            }
            validations(limit: $validationsLimit) {
              count
              edges {
                node {
                  position
                  ...SchemaChangeValidationFields
                }
              }
            }
          }
        }
      }
    }
  }
`,
  [SCHEMA_CHANGE_MIGRATION_FIELDS, SCHEMA_CHANGE_OPERATION_FIELDS, SCHEMA_CHANGE_VALIDATION_FIELDS]
);

export type BeforeMergeResultResponse = ResultOf<typeof BEFORE_MERGE_RESULT>;

export interface GetBeforeMergeResultFromApiParams extends BranchContextParams {
  stepsLimit: number;
  stepsOffset: number;
  migrationsLimit: number;
  validationsLimit: number;
  failingNodesLimit: number;
}

/** The result stored for a merge of the branch into the default branch; the branch of the request selects it. */
export function getBeforeMergeResultFromApi({
  branchName,
  ...variables
}: GetBeforeMergeResultFromApiParams) {
  return graphqlClient.query({
    query: BEFORE_MERGE_RESULT,
    variables,
    context: {
      branch: branchName,
      // Failures render in place on the page.
      processErrorMessage: () => {},
    },
  });
}
