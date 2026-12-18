import type { BeforeMergeDataFailingNodesResponse } from "@/entities/schema-changes/api/get-before-merge-data-failing-nodes-from-api";
import type { BeforeMergeDataValidationsResponse } from "@/entities/schema-changes/api/get-before-merge-data-validations-from-api";
import type { BeforeMergeFailingNodesResponse } from "@/entities/schema-changes/api/get-before-merge-failing-nodes-from-api";
import type { BeforeMergeResultResponse } from "@/entities/schema-changes/api/get-before-merge-result-from-api";
import {
  mapToFailingNodes,
  mapToMigration,
  mapToSchemaChangeOperation,
  mapToValidation,
} from "@/entities/schema-changes/api/schema-change.mappers";
import type {
  BeforeMergeResult,
  BeforeMergeStep,
  BeforeMergeValidation,
} from "@/entities/schema-changes/domain/model/before-merge-result";
import type { FailingNodes, Page } from "@/entities/schema-changes/domain/model/schema-change";

type ResultWire = NonNullable<BeforeMergeResultResponse["InfrahubSchemaChangeBeforeMergeResult"]>;
type StepWire = ResultWire["steps"]["edges"][number]["node"];
type ValidationPageWire = ResultWire["data_validations"];

// gql.tada types the DateTime scalar as unknown; the wire carries an ISO 8601 string.
function toDateTime(value: unknown): string {
  if (typeof value !== "string") {
    throw new Error("Expected an ISO 8601 DateTime string");
  }
  return value;
}

function mapToBeforeMergeValidationPage(page: ValidationPageWire): Page<BeforeMergeValidation> {
  return {
    count: page.count,
    items: page.edges.map(({ node: validation }) => ({
      ...mapToValidation(validation),
      position: validation.position,
    })),
  };
}

function mapToBeforeMergeStep(node: StepWire): BeforeMergeStep {
  return {
    id: node.id,
    position: node.position,
    direction: node.direction,
    status: node.status,
    error: node.error ?? null,
    summary: node.summary,
    target_version: node.target_version ?? null,
    schema_change: node.schema_change
      ? {
          id: node.schema_change.id,
          branch: node.schema_change.branch,
          version: node.schema_change.version ?? null,
        }
      : null,
    left_out_operations: node.left_out_operations.map(({ reason, operation }) => ({
      reason,
      operation: mapToSchemaChangeOperation(operation),
    })),
    migrations: {
      count: node.migrations.count,
      items: node.migrations.edges.map(({ node: migration }) => ({
        migration: mapToMigration(migration),
        causes: migration.causes,
      })),
    },
    validations: mapToBeforeMergeValidationPage(node.validations),
  };
}

export function mapToBeforeMergeResult(wire: ResultWire): BeforeMergeResult {
  return {
    id: wire.id,
    status: wire.status,
    stage: wire.stage ?? null,
    calculated_at: toDateTime(wire.calculated_at),
    out_of_date: wire.out_of_date ?? null,
    error: wire.error ?? null,
    task_id: wire.task_id ?? null,
    refusals: wire.refusals,
    steps: {
      count: wire.steps.count,
      items: wire.steps.edges.map(({ node }) => mapToBeforeMergeStep(node)),
    },
    data_validations: mapToBeforeMergeValidationPage(wire.data_validations),
  };
}

/** A page of the data validations of the result, with the ID of the result that holds them; null when no result is stored. */
export function mapToBeforeMergeDataValidations(
  wire: BeforeMergeDataValidationsResponse
): { resultId: string; validations: Page<BeforeMergeValidation> } | null {
  const result = wire.InfrahubSchemaChangeBeforeMergeResult;
  return result
    ? {
        resultId: result.id,
        validations: mapToBeforeMergeValidationPage(result.data_validations),
      }
    : null;
}

/** The page of failing objects of one validation, or null when the result no longer has that validation. */
export function mapToBeforeMergeFailingNodes(
  wire: BeforeMergeFailingNodesResponse
): FailingNodes | null {
  const validation =
    wire.InfrahubSchemaChangeBeforeMergeResult?.steps.edges[0]?.node.validations.edges[0]?.node;
  return validation ? mapToFailingNodes(validation.failing_nodes) : null;
}

/** The page of failing objects of one data validation, or null when the result no longer has that validation. */
export function mapToBeforeMergeDataFailingNodes(
  wire: BeforeMergeDataFailingNodesResponse
): FailingNodes | null {
  const validation = wire.InfrahubSchemaChangeBeforeMergeResult?.data_validations.edges[0]?.node;
  return validation ? mapToFailingNodes(validation.failing_nodes) : null;
}
