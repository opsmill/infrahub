import { graphql, graphqlClient, type ResultOf } from "@/shared/api/graphql/client";
import type { BranchContextParams } from "@/shared/api/types";

import { BEFORE_MERGE_STEP_FIELDS } from "@/entities/schema-changes/api/get-before-merge-result-from-api";

const BEFORE_MERGE_STEPS = graphql(
  `
  query GetSchemaChangeBeforeMergeSteps(
    $limit: Int!
    $offset: Int!
    $migrationsLimit: Int
    $migrationsOffset: Int
    $validationsLimit: Int
    $validationsOffset: Int
    $failingNodesLimit: Int
  ) {
    InfrahubSchemaChangeBeforeMergeResult {
      id
      steps(limit: $limit, offset: $offset) {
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
  [BEFORE_MERGE_STEP_FIELDS]
);

export type BeforeMergeStepsResponse = ResultOf<typeof BEFORE_MERGE_STEPS>;

export interface GetBeforeMergeStepsFromApiParams extends BranchContextParams {
  limit: number;
  offset: number;
  migrationsLimit: number;
  migrationsOffset?: number;
  validationsLimit: number;
  validationsOffset?: number;
  failingNodesLimit: number;
}

/** One page of the steps of the result stored for the merge of the branch, with the ID of that result. */
export function getBeforeMergeStepsFromApi({
  branchName,
  ...variables
}: GetBeforeMergeStepsFromApiParams) {
  return graphqlClient.query({
    query: BEFORE_MERGE_STEPS,
    variables,
    context: {
      branch: branchName,
      // Failures render in place on the page.
      processErrorMessage: () => {},
    },
  });
}
