import { graphql, graphqlClient, type VariablesOf } from "@/shared/api/graphql/client";
import type { BranchContextParams } from "@/shared/api/types";

const APPLY_STAGED_SCHEMA_CHANGE = graphql(`
  mutation ApplyStagedSchemaChange($schemaChangeId: String!) {
    SchemaChangeStagedApply(schema_change_id: $schemaChangeId) {
      ok
      task {
        id
      }
    }
  }
`);

export interface ApplyStagedSchemaChangeFromApiParams
  extends BranchContextParams,
    VariablesOf<typeof APPLY_STAGED_SCHEMA_CHANGE> {}

export function applyStagedSchemaChangeFromApi({
  branchName,
  ...variables
}: ApplyStagedSchemaChangeFromApiParams) {
  return graphqlClient.mutate({
    mutation: APPLY_STAGED_SCHEMA_CHANGE,
    variables,
    context: {
      branch: branchName,
      // The page tells the reader what failed.
      processErrorMessage: () => {},
    },
  });
}
