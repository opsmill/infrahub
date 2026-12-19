import {
  graphql,
  graphqlClient,
  type ResultOf,
  type VariablesOf,
} from "@/shared/api/graphql/client";
import type { BranchContextParams } from "@/shared/api/types";

import {
  LISTED_SCHEMA_CHANGE_STATUSES,
  SCHEMA_CHANGE_SUMMARY_FIELDS,
} from "@/entities/schema-changes/api/schema-change-fields-query";

// The history lists the staged schema change first, wherever its creation date puts it among the others.
const SCHEMA_CHANGES = graphql(
  `
  query GetSchemaChanges(
    $limit: Int
    $offset: Int
    $status: [SchemaChangeStatus!]
    $withStaged: Boolean!
  ) {
    InfrahubSchemaChange(limit: $limit, offset: $offset, status: $status) {
      count
      edges {
        node {
          ...SchemaChangeSummaryFields
        }
      }
    }
    staged: InfrahubSchemaChange(status: [STAGED], limit: 1) @include(if: $withStaged) {
      edges {
        node {
          ...SchemaChangeSummaryFields
        }
      }
    }
  }
`,
  [SCHEMA_CHANGE_SUMMARY_FIELDS]
);

export type SchemaChangesResponse = ResultOf<typeof SCHEMA_CHANGES>;

export type GetSchemaChangesFromApiParams = BranchContextParams &
  Omit<VariablesOf<typeof SCHEMA_CHANGES>, "withStaged" | "status">;

/** One page of the history of the branch, with its staged schema change on the first page. */
export function getSchemaChangesFromApi({
  branchName,
  limit,
  offset,
}: GetSchemaChangesFromApiParams) {
  return graphqlClient.query({
    query: SCHEMA_CHANGES,
    variables: {
      limit,
      offset,
      status: LISTED_SCHEMA_CHANGE_STATUSES,
      withStaged: !offset,
    },
    context: {
      branch: branchName,
      // Failures render in place on the page.
      processErrorMessage: () => {},
    },
  });
}
