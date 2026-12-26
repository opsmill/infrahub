import { graphql, graphqlClient } from "@/shared/api/graphql/client";
import type { BranchContextParams } from "@/shared/api/types";

const BRANCH_SCHEMA_VERSION = graphql(`
  query GetBranchSchemaVersion {
    InfrahubSchemaChange(status: [APPLIED], limit: 1) {
      edges {
        node {
          version
        }
      }
    }
  }
`);

/** The newest applied schema change of the branch, which holds the version of its schema. */
export function getBranchSchemaVersionFromApi({ branchName }: BranchContextParams) {
  return graphqlClient.query({
    query: BRANCH_SCHEMA_VERSION,
    context: {
      branch: branchName,
      // Failures render in place in the details of the branch.
      processErrorMessage: () => {},
    },
  });
}
