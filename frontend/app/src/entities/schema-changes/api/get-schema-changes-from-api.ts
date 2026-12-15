import {
  graphql,
  graphqlClient,
  type ResultOf,
  type VariablesOf,
} from "@/shared/api/graphql/client";
import type { BranchContextParams } from "@/shared/api/types";

import { SCHEMA_CHANGE_OPERATION_FIELDS } from "@/entities/schema-changes/api/schema-change-fields-query";

const SCHEMA_CHANGE_SUMMARY_FIELDS = graphql(
  `
  fragment SchemaChangeSummaryFields on InfrahubSchemaChangeNode @_unmask {
    id
    name
    summary
    source
    status
    version
    applied_at
    created_at
    operations(limit: 1) {
      count
      edges {
        node {
          ...SchemaChangeOperationFields
        }
      }
    }
  }
`,
  [SCHEMA_CHANGE_OPERATION_FIELDS]
);

// The history lists the staged schema change first, wherever its creation date puts it among the others.
const SCHEMA_CHANGES = graphql(
  `
  query GetSchemaChanges($limit: Int, $offset: Int, $withStaged: Boolean!) {
    InfrahubSchemaChange(limit: $limit, offset: $offset) {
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

export interface GetSchemaChangesFromApiParams
  extends BranchContextParams,
    Omit<VariablesOf<typeof SCHEMA_CHANGES>, "withStaged"> {}

export function getSchemaChangesFromApi({
  branchName,
  limit,
  offset,
}: GetSchemaChangesFromApiParams) {
  return graphqlClient.query({
    query: SCHEMA_CHANGES,
    variables: { limit, offset, withStaged: !offset },
    context: {
      branch: branchName,
      // Failures render in place on the page.
      processErrorMessage: () => {},
    },
  });
}
