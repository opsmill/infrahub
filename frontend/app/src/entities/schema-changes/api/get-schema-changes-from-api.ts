import {
  graphql,
  graphqlClient,
  type ResultOf,
  type VariablesOf,
} from "@/shared/api/graphql/client";
import { SchemaChangeStatus } from "@/shared/api/graphql/generated/types";
import type { BranchContextParams } from "@/shared/api/types";

import {
  LISTED_SCHEMA_CHANGE_STATUSES,
  SCHEMA_CHANGE_SUMMARY_FIELDS,
} from "@/entities/schema-changes/api/schema-change-fields-query";
import type { SchemaChangeHistoryScope } from "@/entities/schema-changes/domain/model/schema-change";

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

export type GetSchemaChangesFromApiParams = BranchContextParams & {
  scope: SchemaChangeHistoryScope;
} & Omit<VariablesOf<typeof SCHEMA_CHANGES>, "withStaged" | "status">;

/** One page of branch or merge history. Only the first branch page requests the staged revision. */
export function getSchemaChangesFromApi({
  branchName,
  scope,
  limit,
  offset,
}: GetSchemaChangesFromApiParams) {
  return graphqlClient.query({
    query: SCHEMA_CHANGES,
    variables: {
      limit,
      offset,
      status: scope === "MERGE" ? [SchemaChangeStatus.APPLIED] : LISTED_SCHEMA_CHANGE_STATUSES,
      withStaged: scope === "BRANCH" && !offset,
    },
    context: {
      branch: branchName,
      // Failures render in place on the page.
      processErrorMessage: () => {},
    },
  });
}
