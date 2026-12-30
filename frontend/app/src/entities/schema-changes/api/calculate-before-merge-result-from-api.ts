import { graphql, graphqlClient } from "@/shared/api/graphql/client";
import type { BranchContextParams } from "@/shared/api/types";

const CALCULATE_BEFORE_MERGE_RESULT = graphql(`
  mutation CalculateSchemaChangeBeforeMergeResult {
    SchemaChangeBeforeMergeResultCalculate {
      ok
      started
    }
  }
`);

export type CalculateBeforeMergeResultFromApiParams = BranchContextParams;

/** Starts the check of the merge into the default branch of the branch that the request is sent to. */
export function calculateBeforeMergeResultFromApi({
  branchName,
}: CalculateBeforeMergeResultFromApiParams) {
  return graphqlClient.mutate({
    mutation: CALCULATE_BEFORE_MERGE_RESULT,
    context: {
      branch: branchName,
      // The page tells the reader what failed.
      processErrorMessage: () => {},
    },
  });
}
