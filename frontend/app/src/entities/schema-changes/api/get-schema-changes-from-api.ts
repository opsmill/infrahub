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
    $branchHistory: Boolean!
  ) {
    InfrahubSchemaChange(limit: $limit, offset: $offset, status: $status) {
      count
      edges {
        node {
          ...SchemaChangeSummaryFields
          load_step: steps(limit: 1) @include(if: $branchHistory) {
            edges {
              node {
                error
                application {
                  error
                }
              }
            }
          }
        }
      }
    }
    revisions: InfrahubSchemaChange(status: [APPLIED]) @include(if: $branchHistory) {
      count
    }
  }
`,
  [SCHEMA_CHANGE_SUMMARY_FIELDS]
);

export type SchemaChangesResponse = ResultOf<typeof SCHEMA_CHANGES>;

export type GetSchemaChangesFromApiParams = BranchContextParams & {
  scope: SchemaChangeHistoryScope;
} & Omit<VariablesOf<typeof SCHEMA_CHANGES>, "status" | "branchHistory">;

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
      branchHistory: scope === "BRANCH",
      status:
        scope === "MERGE"
          ? [SchemaChangeStatus.APPLIED]
          : [SchemaChangeStatus.APPLIED, SchemaChangeStatus.RUNNING, SchemaChangeStatus.FAILED],
    },
    context: {
      branch: branchName,
      // Failures render in place on the page.
      processErrorMessage: () => {},
    },
  });
}
