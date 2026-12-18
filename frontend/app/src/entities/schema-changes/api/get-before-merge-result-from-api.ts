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
    $dataValidationsLimit: Int
    $failingNodesLimit: Int
  ) {
    InfrahubSchemaChangeBeforeMergeResult {
      id
      status
      stage
      calculated_at
      out_of_date
      error
      task_id
      refusals
      data_validations(limit: $dataValidationsLimit) {
        count
        edges {
          node {
            position
            ...SchemaChangeValidationFields
          }
        }
      }
      steps(limit: $stepsLimit, offset: $stepsOffset) {
        count
        edges {
          node {
            id
            position
            direction
            status
            error
            summary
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
  dataValidationsLimit: number;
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
