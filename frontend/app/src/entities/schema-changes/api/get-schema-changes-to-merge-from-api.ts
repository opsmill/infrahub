import { graphql, graphqlClient } from "@/shared/api/graphql/client";
import { SchemaChangeStatus } from "@/shared/api/graphql/generated/types";
import type { BranchContextParams } from "@/shared/api/types";

import { SCHEMA_CHANGE_SUMMARY_FIELDS } from "@/entities/schema-changes/api/schema-change-fields-query";

const SCHEMA_CHANGES_TO_MERGE = graphql(
  `
  query GetSchemaChangesToMerge($limit: Int, $offset: Int, $status: [SchemaChangeStatus!]) {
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

export interface GetSchemaChangesToMergeFromApiParams extends BranchContextParams {
  limit: number;
  offset: number;
}

/** One page of the schema changes of the branch that its merge applies to the default branch, the newest first. */
export function getSchemaChangesToMergeFromApi({
  branchName,
  limit,
  offset,
}: GetSchemaChangesToMergeFromApiParams) {
  return graphqlClient.query({
    query: SCHEMA_CHANGES_TO_MERGE,
    variables: { limit, offset, status: [SchemaChangeStatus.APPLIED] },
    context: {
      branch: branchName,
      // Failures render in place on the page.
      processErrorMessage: () => {},
    },
  });
}
