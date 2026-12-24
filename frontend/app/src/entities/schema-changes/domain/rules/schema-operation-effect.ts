import {
  SchemaChangeValidationResult,
  SchemaOperationType,
} from "@/shared/api/graphql/generated/types";

import type {
  SchemaChangeOperationWithMigrationCount,
  SchemaChangeValidation,
} from "@/entities/schema-changes/domain/model/schema-change";
import {
  OPERATION_EFFECTS,
  type OperationEffect,
} from "@/entities/schema-changes/domain/model/schema-operation-effect";

const REMOVAL_TYPES: ReadonlySet<SchemaOperationType> = new Set([
  SchemaOperationType.NODE_REMOVE,
  SchemaOperationType.ELEMENT_REMOVE,
]);

const FAILED_RESULTS: ReadonlySet<SchemaChangeValidationResult> = new Set([
  SchemaChangeValidationResult.FAILED,
  SchemaChangeValidationResult.ERROR,
]);

/**
 * The operations that a failed validation marks as failed. A validation that names no cause marks no
 * operation: it is shown at the level of the schema change.
 */
export interface OperationFailures {
  /** The operations that a failed validation names as its cause. */
  positions: readonly number[];
}

export const NO_OPERATION_FAILURES: OperationFailures = { positions: [] };

/** The operations that the validations that failed or could not run name as their cause. */
export function getOperationFailures(validations: SchemaChangeValidation[]): OperationFailures {
  return {
    positions: validations
      .filter((validation) => FAILED_RESULTS.has(validation.result))
      .flatMap((validation) => validation.cause_positions),
  };
}

type OperationMode = "PAST" | "PLANNED" | "UNKNOWN";

export function getOperationEffect(
  operation: SchemaChangeOperationWithMigrationCount,
  failures: OperationFailures,
  mode: OperationMode = "PAST"
): OperationEffect {
  const staged = mode !== "PAST";
  if (
    (!staged && operation.has_failed_migration) ||
    failures.positions.includes(operation.position)
  ) {
    return "FAILED";
  }
  if (mode === "UNKNOWN") return "DATA_NOT_COUNTED";
  if ((staged ? operation.planned_migration_counts.length : operation.migration_count) === 0)
    return "NO_MIGRATION";
  if (staged) {
    const counts = operation.planned_migration_counts.flatMap(
      ({ kind_counts }) => kind_counts ?? []
    );
    if (counts.some((count) => count.deleted_count > 0)) return "DELETED_DATA";
    if (counts.some((count) => count.node_count > 0)) return "CHANGED_DATA";
    return operation.planned_migration_counts.some(({ kind_counts }) => kind_counts === null)
      ? "DATA_NOT_COUNTED"
      : "NO_DATA_CHANGE";
  }
  return REMOVAL_TYPES.has(operation.operation_type) ? "DELETED_DATA" : "CHANGED_DATA";
}

export interface OperationEffectGroup {
  effect: OperationEffect;
  operations: SchemaChangeOperationWithMigrationCount[];
}

/** The operations grouped by effect, the worst first, each group in the order the operations apply. */
export function groupOperationsByEffect(
  operations: SchemaChangeOperationWithMigrationCount[],
  failures: OperationFailures,
  mode: OperationMode = "PAST"
): OperationEffectGroup[] {
  const groups = new Map<OperationEffect, SchemaChangeOperationWithMigrationCount[]>(
    OPERATION_EFFECTS.map((effect) => [effect, []])
  );
  for (const operation of operations) {
    groups.get(getOperationEffect(operation, failures, mode))?.push(operation);
  }
  return Array.from(groups, ([effect, operations]) => ({ effect, operations })).filter(
    (group) => group.operations.length > 0
  );
}
