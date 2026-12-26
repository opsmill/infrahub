import {
  graphql,
  graphqlClient,
  type ResultOf,
  type VariablesOf,
} from "@/shared/api/graphql/client";
import type { BranchContextParams } from "@/shared/api/types";

import {
  SCHEMA_CHANGE_MIGRATION_FIELDS,
  SCHEMA_CHANGE_OPERATION_FIELDS,
  SCHEMA_CHANGE_VALIDATION_FIELDS,
} from "@/entities/schema-changes/api/schema-change-fields-query";

const SCHEMA_CHANGE_STEP_FIELDS = graphql(
  `
  fragment SchemaChangeStepFields on InfrahubSchemaChangeStep @_unmask {
    id
    direction
    status
    at
    error
    application {
      id
      type
      status
      branch: target_branch
      source_branch
      at
      updated_at
      error
      final_validations(limit: $validationsLimit, offset: $finalValidationsOffset) {
        count
        edges {
          node {
            ...SchemaChangeValidationFields
          }
        }
      }
    }
    left_out_operations {
      reason
      operation {
        ...SchemaChangeOperationFields
      }
    }
    migrations(limit: $stepMigrationsLimit, offset: $stepMigrationsOffset) {
      count
      edges {
        node {
          ...SchemaChangeMigrationFields
        }
      }
    }
    validations(limit: $validationsLimit) {
      count
      edges {
        node {
          ...SchemaChangeValidationFields
        }
      }
    }
  }
`,
  [SCHEMA_CHANGE_MIGRATION_FIELDS, SCHEMA_CHANGE_OPERATION_FIELDS, SCHEMA_CHANGE_VALIDATION_FIELDS]
);

const IMPACT_STEP_FIELDS = graphql(
  `
  fragment SchemaChangeImpactStepFields on InfrahubSchemaChangeStep @_unmask {
    id
    status
    error
    migrations(limit: $impactMigrationsLimit, offset: $impactMigrationsOffset) {
      count
      edges {
        node {
          ...SchemaChangeMigrationFields
        }
      }
    }
    validations(limit: $validationsLimit, offset: $impactValidationsOffset) {
      count
      edges {
        node {
          ...SchemaChangeValidationFields
        }
      }
    }
  }
`,
  [SCHEMA_CHANGE_MIGRATION_FIELDS, SCHEMA_CHANGE_VALIDATION_FIELDS]
);

const SCHEMA_CHANGE = graphql(
  `
  query GetSchemaChange(
    $schemaChangeId: String!
    $stepsLimit: Int
    $stepMigrationsLimit: Int
    $stepMigrationsOffset: Int
    $finalValidationsOffset: Int
    $impactMigrationsOffset: Int
    $impactValidationsOffset: Int
    $impactMigrationsLimit: Int
    $validationsLimit: Int
    $failingNodesLimit: Int
  ) {
    InfrahubSchemaChange(ids: [$schemaChangeId], limit: 1) {
      edges {
        node {
          id
          name
          summary
          branch
          source
          status
          version
          applied_at
          created_at
          expected_version
          impact {
            id
            status
            stage
            calculated_at
            data_changed
            out_of_date
            error
            task_id
            schema_error
            invalid_operations {
              position
              reason
              current_value
            }
            steps(limit: $stepsLimit) {
              count
              edges {
                node {
                  ...SchemaChangeImpactStepFields
                }
              }
            }
          }
          parent {
            id
            name
            branch
            version
          }
          operations(limit: 1) {
            count
            edges {
              node {
                ...SchemaChangeOperationFields
              }
            }
          }
          steps(limit: $stepsLimit) {
            count
            edges {
              node {
                ...SchemaChangeStepFields
              }
            }
          }
        }
      }
    }
  }
`,
  [IMPACT_STEP_FIELDS, SCHEMA_CHANGE_OPERATION_FIELDS, SCHEMA_CHANGE_STEP_FIELDS]
);

export type SchemaChangeResponse = ResultOf<typeof SCHEMA_CHANGE>;

export interface GetSchemaChangeFromApiParams
  extends BranchContextParams,
    VariablesOf<typeof SCHEMA_CHANGE> {}

export function getSchemaChangeFromApi({ branchName, ...variables }: GetSchemaChangeFromApiParams) {
  return graphqlClient.query({
    query: SCHEMA_CHANGE,
    variables,
    context: {
      branch: branchName,
      // Failures render in place on the page.
      processErrorMessage: () => {},
    },
  });
}

const SCHEMA_CHANGE_STEPS = graphql(
  `
  query GetSchemaChangeSteps(
    $schemaChangeId: String!
    $stepsLimit: Int
    $stepsOffset: Int
    $stepMigrationsLimit: Int
    $stepMigrationsOffset: Int
    $finalValidationsOffset: Int
    $validationsLimit: Int
    $failingNodesLimit: Int
  ) {
    InfrahubSchemaChange(ids: [$schemaChangeId], limit: 1) {
      edges {
        node {
          id
          steps(limit: $stepsLimit, offset: $stepsOffset) {
            count
            edges {
              node {
                ...SchemaChangeStepFields
              }
            }
          }
        }
      }
    }
  }
`,
  [SCHEMA_CHANGE_STEP_FIELDS]
);

export interface GetSchemaChangeStepsFromApiParams
  extends BranchContextParams,
    VariablesOf<typeof SCHEMA_CHANGE_STEPS> {}

/** One page of the steps of a schema change, with the same fields as the steps of its detail. */
export function getSchemaChangeStepsFromApi({
  branchName,
  ...variables
}: GetSchemaChangeStepsFromApiParams) {
  return graphqlClient.query({
    query: SCHEMA_CHANGE_STEPS,
    variables,
    context: {
      branch: branchName,
      processErrorMessage: () => {},
    },
  });
}

const IMPACT_STEPS = graphql(
  `
  query GetSchemaChangeImpactSteps(
    $schemaChangeId: String!
    $stepsLimit: Int
    $stepsOffset: Int!
    $impactMigrationsLimit: Int
    $impactMigrationsOffset: Int
    $validationsLimit: Int
    $impactValidationsOffset: Int
    $failingNodesLimit: Int
  ) {
    InfrahubSchemaChange(ids: [$schemaChangeId], limit: 1) {
      edges { node { id impact { id calculated_at steps(limit: $stepsLimit, offset: $stepsOffset) {
        count edges { node { ...SchemaChangeImpactStepFields } }
      } } } }
    }
  }
`,
  [IMPACT_STEP_FIELDS]
);

export function getSchemaChangeImpactStepsFromApi({
  branchName,
  ...variables
}: BranchContextParams & VariablesOf<typeof IMPACT_STEPS>) {
  return graphqlClient.query({
    query: IMPACT_STEPS,
    variables,
    context: { branch: branchName, processErrorMessage: () => {} },
  });
}
