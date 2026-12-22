import {
  graphql,
  graphqlClient,
  type ResultOf,
  type VariablesOf,
} from "@/shared/api/graphql/client";
import { SchemaChangeStatus } from "@/shared/api/graphql/generated/types";
import type { BranchContextParams } from "@/shared/api/types";

import { SCHEMA_CHANGE_SUMMARY_FIELDS } from "@/entities/schema-changes/api/schema-change-fields-query";
import type { SchemaChangeHistoryScope } from "@/entities/schema-changes/domain/model/schema-change";

const SCHEMA_CHANGES = graphql(
  `
  query GetSchemaChanges(
    $limit: Int
    $offset: Int
    $status: [SchemaChangeStatus!]
  ) {
    InfrahubSchemaChange(limit: $limit, offset: $offset, status: $status) {
      count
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
} & Omit<VariablesOf<typeof SCHEMA_CHANGES>, "status">;

/** One page of branch or merge history. */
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
      status:
        scope === "MERGE"
          ? [SchemaChangeStatus.APPLIED]
          : [SchemaChangeStatus.APPLIED, SchemaChangeStatus.RUNNING],
    },
    context: {
      branch: branchName,
      // Failures render in place on the page.
      processErrorMessage: () => {},
    },
  });
}
