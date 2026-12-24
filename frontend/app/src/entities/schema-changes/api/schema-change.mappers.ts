import {
  SchemaChangeApplicationType,
  SchemaChangeMigrationStatus,
} from "@/shared/api/graphql/generated/types";

import type { FailedSchemaLoadsResponse } from "@/entities/schema-changes/api/get-failed-schema-loads-from-api";
import type { SchemaChangeResponse } from "@/entities/schema-changes/api/get-schema-change-from-api";
import type { SchemaChangeOperationMigrationsResponse } from "@/entities/schema-changes/api/get-schema-change-operation-migrations-from-api";
import type { SchemaChangeOperationsResponse } from "@/entities/schema-changes/api/get-schema-change-operations-from-api";
import type { SchemaChangeStepMigrationsResponse } from "@/entities/schema-changes/api/get-schema-change-step-migrations-from-api";
import type { SchemaChangesResponse } from "@/entities/schema-changes/api/get-schema-changes-from-api";
import type { StagedSchemaChangeResponse } from "@/entities/schema-changes/api/get-staged-schema-change-from-api";
import type {
  FailedSchemaLoad,
  FailingNodes,
  ImpactStep,
  JsonValue,
  OperationMigration,
  Page,
  SchemaChangeDetail,
  SchemaChangeHistoryPage,
  SchemaChangeImpact,
  SchemaChangeMigration,
  SchemaChangeOperation,
  SchemaChangeOperationWithMigrationCount,
  SchemaChangeStep,
  SchemaChangeSummary,
  SchemaChangeValidation,
} from "@/entities/schema-changes/domain/model/schema-change";
import type { StagedSchemaChange } from "@/entities/schema-changes/domain/model/staged-schema-change";

type SummaryWire = SchemaChangesResponse["InfrahubSchemaChange"]["edges"][number]["node"];
type DetailWire = SchemaChangeResponse["InfrahubSchemaChange"]["edges"][number]["node"];
type SummaryFieldsWire = Omit<SummaryWire, "operations">;
type StepWire = DetailWire["steps"]["edges"][number]["node"];
type ImpactWire = NonNullable<DetailWire["impact"]>;
type ImpactStepWire = ImpactWire["steps"]["edges"][number]["node"];
type StagedWire = StagedSchemaChangeResponse["InfrahubSchemaChange"]["edges"][number]["node"];
type ValidationWire = StepWire["validations"]["edges"][number]["node"];
type FailingNodeWire = ValidationWire["failing_nodes"]["edges"][number]["node"];
type MigrationWire = StepWire["migrations"]["edges"][number]["node"];
type OperationWire = StepWire["left_out_operations"][number]["operation"];
type OperationsWire =
  SchemaChangeOperationsResponse["InfrahubSchemaChange"]["edges"][number]["node"]["operations"];
type OperationMigrationsWire =
  SchemaChangeOperationMigrationsResponse["InfrahubSchemaChange"]["edges"][number]["node"]["operations"]["edges"][number]["node"]["migrations"];
type StepMigrationsWire =
  SchemaChangeStepMigrationsResponse["InfrahubSchemaChange"]["edges"][number]["node"]["steps"]["edges"][number]["node"]["migrations"];

// gql.tada types the DateTime and GenericScalar scalars as unknown; the wire carries ISO 8601 strings and JSON.
export function toDateTime(value: unknown): string {
  if (typeof value !== "string") {
    throw new Error("Expected an ISO 8601 DateTime string");
  }
  return value;
}

function toDateTimeOrNull(value: unknown): string | null {
  return value === null || value === undefined ? null : toDateTime(value);
}

function isJsonValue(value: unknown): value is JsonValue {
  if (value === null) return true;
  if (typeof value === "string" || typeof value === "number" || typeof value === "boolean") {
    return true;
  }
  if (Array.isArray(value)) return value.every(isJsonValue);
  if (typeof value === "object") return Object.values(value).every(isJsonValue);
  return false;
}

function toJsonValue(value: unknown): JsonValue {
  if (value === undefined) return null;
  if (!isJsonValue(value)) {
    throw new Error("Expected a JSON value");
  }
  return value;
}

function mapToSchemaChangeFields(
  node: SummaryFieldsWire
): Omit<SchemaChangeSummary, "operation_count" | "first_operation"> {
  return {
    id: node.id,
    name: node.name,
    summary: node.summary,
    source: node.source,
    status: node.status,
    version: node.version ?? null,
    applied_at: toDateTimeOrNull(node.applied_at),
    created_at: toDateTime(node.created_at),
  };
}

export function mapToSchemaChangeSummary(node: SummaryWire): SchemaChangeSummary {
  const firstOperation = node.operations.edges[0]?.node;
  return {
    ...mapToSchemaChangeFields(node),
    operation_count: node.operations.count,
    first_operation: firstOperation ? mapToSchemaChangeOperation(firstOperation) : null,
  };
}

export function mapToFailedSchemaLoads(
  loads: FailedSchemaLoadsResponse["InfrahubSchemaChange"]
): Page<FailedSchemaLoad> {
  return {
    count: loads.count,
    items: loads.edges.map(({ node }) => {
      const step = node.steps.edges[0]?.node;
      return {
        id: node.id,
        created_at: toDateTime(node.created_at),
        error: step?.error ?? step?.application?.error ?? null,
      };
    }),
  };
}

export function mapToSchemaChangeSummaryPage(wire: SchemaChangesResponse): SchemaChangeHistoryPage {
  return {
    count: wire.InfrahubSchemaChange.count,
    items: wire.InfrahubSchemaChange.edges.map(({ node }) => mapToSchemaChangeSummary(node)),
  };
}

export function mapToMigration(node: MigrationWire): SchemaChangeMigration {
  return {
    id: node.id,
    migration_name: node.migration_name,
    path: node.path,
    schema_kind: node.schema_kind,
    field_name: node.field_name ?? null,
    property_name: node.property_name ?? null,
    status: node.status,
    errors: node.errors,
    kind_counts: node.kind_counts ?? null,
    kind_counts_unknown_reason: node.kind_counts_unknown_reason ?? null,
  };
}

export function mapToSchemaChangeOperation(node: OperationWire): SchemaChangeOperation {
  return {
    position: node.position,
    operation_type: node.operation_type,
    kind: node.kind,
    node_type: node.node_type ?? null,
    section: node.section ?? null,
    element_name: node.element_name ?? null,
    property_name: node.property_name ?? null,
    previous_value: toJsonValue(node.previous_value),
    value: toJsonValue(node.value),
  };
}

export function mapToFailingNodes(wire: ValidationWire["failing_nodes"]): FailingNodes {
  return {
    count: wire.count,
    hidden_count: wire.hidden_count,
    total: wire.total,
    items: wire.edges.map(({ node: failing }: { node: FailingNodeWire }) => ({
      id: failing.id,
      kind: failing.kind ?? null,
      display_label: failing.display_label ?? null,
      detail: failing.detail ?? null,
    })),
  };
}

export function mapToValidation(node: ValidationWire): SchemaChangeValidation {
  return {
    id: node.id,
    constraint_name: node.constraint_name,
    path: node.path,
    result: node.result,
    error: node.error ?? null,
    failing_nodes: mapToFailingNodes(node.failing_nodes),
    cause_positions: node.causes.map(({ position }) => position),
  };
}

function mapToValidationPage(wire: StepWire["validations"]): Page<SchemaChangeValidation> {
  return { count: wire.count, items: wire.edges.map(({ node }) => mapToValidation(node)) };
}

type ApplicationStepWire = StepWire & { application: NonNullable<StepWire["application"]> };

// The API shares the step type with an impact, whose steps have no application; a schema change's own steps always name one.
function isApplicationStep(node: StepWire): node is ApplicationStepWire {
  return node.application !== null;
}

function mapToStep(node: ApplicationStepWire): SchemaChangeStep {
  return {
    id: node.id,
    direction: node.direction,
    status: node.status,
    at: toDateTimeOrNull(node.at),
    error: node.error ?? null,
    application: {
      id: node.application.id,
      type: node.application.type,
      status: node.application.status,
      branch: node.application.branch,
      source_branch: node.application.source_branch ?? null,
      at: toDateTime(node.application.at),
      updated_at: toDateTime(node.application.updated_at),
      error: node.application.error ?? null,
      final_validations: mapToValidationPage(node.application.final_validations),
    },
    left_out_operations: node.left_out_operations.map((leftOut) => ({
      reason: leftOut.reason,
      operation: mapToSchemaChangeOperation(leftOut.operation),
    })),
    migrations: mapToStepMigrationPage(node.migrations),
    validations: mapToValidationPage(node.validations),
  };
}

function mapToImpactStep(node: ImpactStepWire): ImpactStep {
  return {
    id: node.id,
    status: node.status,
    error: node.error ?? null,
    migrations: mapToStepMigrationPage(node.migrations),
    validations: mapToValidationPage(node.validations),
  };
}

function mapToImpact(node: ImpactWire): SchemaChangeImpact {
  return {
    id: node.id,
    status: node.status,
    stage: node.stage ?? null,
    calculated_at: toDateTime(node.calculated_at),
    data_changed: node.data_changed ?? null,
    out_of_date: node.out_of_date ?? null,
    error: node.error ?? null,
    task_id: node.task_id ?? null,
    schema_error: node.schema_error ?? null,
    invalid_operations: node.invalid_operations.map(({ position, reason, current_value }) => ({
      position,
      reason,
      current_value: toJsonValue(current_value),
    })),
    steps: {
      count: node.steps.count,
      items: node.steps.edges.map(({ node: step }) => mapToImpactStep(step)),
    },
  };
}

export function mapToSchemaChangeDetail(node: DetailWire): SchemaChangeDetail {
  return {
    ...mapToSchemaChangeSummary(node),
    branch: node.branch,
    expected_version: node.expected_version ?? null,
    impact: node.impact ? mapToImpact(node.impact) : null,
    parent: node.parent
      ? {
          id: node.parent.id,
          name: node.parent.name,
          branch: node.parent.branch,
          version: node.parent.version,
        }
      : null,
    steps: {
      count: node.steps.count,
      items: node.steps.edges
        .map(({ node: step }) => step)
        .filter(isApplicationStep)
        .map(mapToStep),
    },
  };
}

export function mapToSchemaChangeOperationPage(
  wire: OperationsWire
): Page<SchemaChangeOperationWithMigrationCount> {
  return {
    count: wire.count,
    items: wire.edges.map(({ node }) => ({
      ...mapToSchemaChangeOperation(node),
      migration_count: node.migrations.count,
      has_failed_migration: node.migrations.edges.some(
        ({ node: migration }) => migration.status === SchemaChangeMigrationStatus.FAILED
      ),
      planned_migration_counts: node.migrations.edges
        .filter(({ node }) => node.status === SchemaChangeMigrationStatus.PLANNED)
        .map(({ node: migration }) => ({
          migration_name: migration.migration_name,
          kind_counts: migration.kind_counts ?? null,
        })),
    })),
  };
}

export function mapToOperationMigrationPage(
  wire: OperationMigrationsWire
): Page<OperationMigration> {
  return {
    count: wire.count,
    items: wire.edges.map(({ cause, node }) => ({ cause, migration: mapToMigration(node) })),
  };
}

export function mapToStepMigrationPage(
  wire: StepMigrationsWire | StepWire["migrations"] | ImpactStepWire["migrations"]
): Page<SchemaChangeMigration> {
  return { count: wire.count, items: wire.edges.map(({ node }) => mapToMigration(node)) };
}

export function mapToStagedSchemaChange(node: StagedWire): StagedSchemaChange {
  return {
    id: node.id,
    name: node.name,
    impact: node.impact
      ? {
          status: node.impact.status,
          calculated_at: toDateTime(node.impact.calculated_at),
          out_of_date: node.impact.out_of_date ?? null,
          schema_error: node.impact.schema_error ?? null,
          invalid_operations: node.impact.invalid_operations,
          steps: { items: node.impact.steps.edges.map(({ node: step }) => step) },
        }
      : null,
    applies: node.steps.edges.flatMap(({ node: { application } }) =>
      application?.type === SchemaChangeApplicationType.APPLY
        ? [
            {
              status: application.status,
              at: toDateTime(application.at),
              updated_at: toDateTime(application.updated_at),
              error: application.error ?? null,
            },
          ]
        : []
    ),
  };
}
