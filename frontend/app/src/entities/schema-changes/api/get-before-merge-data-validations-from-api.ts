import { graphql, graphqlClient, type ResultOf } from "@/shared/api/graphql/client";
import type { BranchContextParams } from "@/shared/api/types";

import { SCHEMA_CHANGE_VALIDATION_FIELDS } from "@/entities/schema-changes/api/schema-change-fields-query";

const BEFORE_MERGE_DATA_VALIDATIONS = graphql(
  `
  query GetSchemaChangeBeforeMergeDataValidations(
    $limit: Int!
    $offset: Int!
    $failingNodesLimit: Int
  ) {
    InfrahubSchemaChangeBeforeMergeResult {
      id
      data_validations(limit: $limit, offset: $offset) {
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
`,
  [SCHEMA_CHANGE_VALIDATION_FIELDS]
);

export type BeforeMergeDataValidationsResponse = ResultOf<typeof BEFORE_MERGE_DATA_VALIDATIONS>;

export interface GetBeforeMergeDataValidationsFromApiParams extends BranchContextParams {
  limit: number;
  offset: number;
  failingNodesLimit: number;
}

/** One page of the validations of the data changes of the branch, in the result stored for its merge. */
export function getBeforeMergeDataValidationsFromApi({
  branchName,
  ...variables
}: GetBeforeMergeDataValidationsFromApiParams) {
  return graphqlClient.query({
    query: BEFORE_MERGE_DATA_VALIDATIONS,
    variables,
    context: {
      branch: branchName,
      // Failures render in place on the page.
      processErrorMessage: () => {},
    },
  });
}
