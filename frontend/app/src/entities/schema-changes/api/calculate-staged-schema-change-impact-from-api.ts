import { graphql, graphqlClient } from "@/shared/api/graphql/client";
import type { BranchContextParams } from "@/shared/api/types";

const CALCULATE_STAGED_SCHEMA_CHANGE_IMPACT = graphql(`
  mutation CalculateStagedSchemaChangeImpact {
    SchemaChangeStagedImpactCalculate {
      ok
      task {
        id
      }
    }
  }
`);

export type CalculateStagedSchemaChangeImpactFromApiParams = BranchContextParams;

export function calculateStagedSchemaChangeImpactFromApi({
  branchName,
}: CalculateStagedSchemaChangeImpactFromApiParams) {
  return graphqlClient.mutate({
    mutation: CALCULATE_STAGED_SCHEMA_CHANGE_IMPACT,
    context: {
      branch: branchName,
      // The page tells the reader what failed.
      processErrorMessage: () => {},
    },
  });
}
