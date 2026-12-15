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
} from "@/entities/schema-changes/domain/model/before-merge-result";
import type { FailingNodes } from "@/entities/schema-changes/domain/model/schema-change";

type ResultWire = NonNullable<BeforeMergeResultResponse["InfrahubSchemaChangeBeforeMergeResult"]>;
type StepWire = ResultWire["steps"]["edges"][number]["node"];

// gql.tada types the DateTime scalar as unknown; the wire carries an ISO 8601 string.
function toDateTime(value: unknown): string {
  if (typeof value !== "string") {
    throw new Error("Expected an ISO 8601 DateTime string");
  }
  return value;
}

function mapToBeforeMergeStep(node: StepWire): BeforeMergeStep {
  return {
    id: node.id,
    position: node.position,
    direction: node.direction,
    status: node.status,
    error: node.error ?? null,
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
    validations: {
      count: node.validations.count,
      items: node.validations.edges.map(({ node: validation }) => ({
        ...mapToValidation(validation),
        position: validation.position,
      })),
    },
  };
}

export function mapToBeforeMergeResult(wire: ResultWire): BeforeMergeResult {
  return {
    id: wire.id,
    status: wire.status,
    calculated_at: toDateTime(wire.calculated_at),
    out_of_date: wire.out_of_date ?? null,
    error: wire.error ?? null,
    refusals: wire.refusals,
    steps: {
      count: wire.steps.count,
      items: wire.steps.edges.map(({ node }) => mapToBeforeMergeStep(node)),
    },
  };
}

/** The page of failing objects of one validation, or null when the result no longer has that validation. */
export function mapToBeforeMergeFailingNodes(
  wire: BeforeMergeFailingNodesResponse
): FailingNodes | null {
  const validation =
    wire.InfrahubSchemaChangeBeforeMergeResult?.steps.edges[0]?.node.validations.edges[0]?.node;
  return validation ? mapToFailingNodes(validation.failing_nodes) : null;
}
