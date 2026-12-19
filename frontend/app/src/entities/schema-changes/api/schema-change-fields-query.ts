import { graphql } from "@/shared/api/graphql/client";
import { SchemaChangeStatus } from "@/shared/api/graphql/generated/types";

export const SCHEMA_CHANGE_MIGRATION_FIELDS = graphql(`
  fragment SchemaChangeMigrationFields on InfrahubSchemaChangeMigration @_unmask {
    id
    migration_name
    path
    schema_kind
    field_name
    property_name
    status
    errors
    kind_counts {
      kind
      node_count
      deleted_count
    }
    kind_counts_unknown_reason
  }
`);

export const SCHEMA_CHANGE_OPERATION_FIELDS = graphql(`
  fragment SchemaChangeOperationFields on InfrahubSchemaChangeOperation @_unmask {
    position
    operation_type
    kind
    node_type
    section
    element_name
    property_name
    previous_value
    value
  }
`);

export const SCHEMA_CHANGE_VALIDATION_FIELDS = graphql(`
  fragment SchemaChangeValidationFields on InfrahubSchemaChangeValidation @_unmask {
    id
    constraint_name
    path
    result
    error
    causes {
      position
    }
    failing_nodes(limit: $failingNodesLimit) {
      count
      hidden_count
      total
      edges {
        node {
          id
          kind
          display_label
          detail
        }
      }
    }
  }
`);

export const SCHEMA_CHANGE_SUMMARY_FIELDS = graphql(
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

// A failed load is shown as an attempt, not as a revision of the history, so the history leaves it out.
export const LISTED_SCHEMA_CHANGE_STATUSES = Object.values(SchemaChangeStatus).filter(
  (status) => status !== SchemaChangeStatus.FAILED
);
