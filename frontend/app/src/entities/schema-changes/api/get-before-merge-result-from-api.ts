import { graphql, graphqlClient, type ResultOf } from "@/shared/api/graphql/client";
import type { BranchContextParams } from "@/shared/api/types";

import {
  SCHEMA_CHANGE_MIGRATION_FIELDS,
  SCHEMA_CHANGE_OPERATION_FIELDS,
  SCHEMA_CHANGE_VALIDATION_FIELDS,
} from "@/entities/schema-changes/api/schema-change-fields-query";

/** The fields of a step of the result, with the first page of its migrations and of its validations. */
export const BEFORE_MERGE_STEP_FIELDS = graphql(
  `
  fragment BeforeMergeStepFields on InfrahubSchemaChangeStep @_unmask {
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
    migrations(limit: $migrationsLimit, offset: $migrationsOffset) {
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
    validations(limit: $validationsLimit, offset: $validationsOffset) {
      count
      edges {
        node {
          position
          ...SchemaChangeValidationFields
        }
      }
    }
  }
`,
  [SCHEMA_CHANGE_MIGRATION_FIELDS, SCHEMA_CHANGE_OPERATION_FIELDS, SCHEMA_CHANGE_VALIDATION_FIELDS]
);

const BEFORE_MERGE_RESULT = graphql(
  `
  query GetSchemaChangeBeforeMergeResult(
    $stepsLimit: Int
    $migrationsLimit: Int
    $migrationsOffset: Int
    $validationsLimit: Int
    $validationsOffset: Int
    $dataValidationsLimit: Int
    $failingNodesLimit: Int
  ) {
    InfrahubSchemaChangeBeforeMergeResult {
      id
      status
      stage
      calculated_at
      out_of_date
      data_changed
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
      steps(limit: $stepsLimit) {
        count
        edges {
          node {
            ...BeforeMergeStepFields
          }
        }
      }
    }
  }
`,
  [BEFORE_MERGE_STEP_FIELDS, SCHEMA_CHANGE_VALIDATION_FIELDS]
);

export type BeforeMergeResultResponse = ResultOf<typeof BEFORE_MERGE_RESULT>;

export interface GetBeforeMergeResultFromApiParams extends BranchContextParams {
  stepsLimit: number;
  migrationsLimit: number;
  validationsLimit: number;
  dataValidationsLimit: number;
  failingNodesLimit: number;
}

/** The result stored for a merge of the branch into the default branch, with the first page of its steps and of its data validations; the branch of the request selects it. */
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
