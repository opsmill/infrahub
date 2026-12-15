import { graphql, graphqlClient } from "@/shared/api/graphql/client";

const CALCULATE_BEFORE_MERGE_RESULT = graphql(`
  mutation CalculateSchemaChangeBeforeMergeResult($branch: String!) {
    SchemaChangeBeforeMergeResultCalculate(data: { branch: $branch }) {
      ok
      started
      task {
        id
      }
    }
  }
`);

export interface CalculateBeforeMergeResultFromApiParams {
  /** The branch whose merge into the default branch is checked. */
  branch: string;
}

export function calculateBeforeMergeResultFromApi({
  branch,
}: CalculateBeforeMergeResultFromApiParams) {
  return graphqlClient.mutate({
    mutation: CALCULATE_BEFORE_MERGE_RESULT,
    variables: { branch },
    context: {
      branch,
      // The page tells the reader what failed.
      processErrorMessage: () => {},
    },
  });
}
