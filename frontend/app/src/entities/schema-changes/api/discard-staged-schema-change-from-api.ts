import { graphql, graphqlClient, type VariablesOf } from "@/shared/api/graphql/client";
import type { BranchContextParams } from "@/shared/api/types";

const DISCARD_STAGED_SCHEMA_CHANGE = graphql(`
  mutation DiscardStagedSchemaChange($schemaChangeId: String!) {
    SchemaChangeStagedDiscard(schema_change_id: $schemaChangeId) {
      ok
    }
  }
`);

export interface DiscardStagedSchemaChangeFromApiParams
  extends BranchContextParams,
    VariablesOf<typeof DISCARD_STAGED_SCHEMA_CHANGE> {}

export function discardStagedSchemaChangeFromApi({
  branchName,
  ...variables
}: DiscardStagedSchemaChangeFromApiParams) {
  return graphqlClient.mutate({
    mutation: DISCARD_STAGED_SCHEMA_CHANGE,
    variables,
    context: {
      branch: branchName,
      // The page tells the reader what failed.
      processErrorMessage: () => {},
    },
  });
}
