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
  positions: number[];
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

export function getOperationEffect(
  operation: SchemaChangeOperationWithMigrationCount,
  failures: OperationFailures
): OperationEffect {
  if (operation.has_failed_migration || failures.positions.includes(operation.position)) {
    return "FAILED";
  }
  if (operation.migration_count === 0) return "NO_MIGRATION";
  return REMOVAL_TYPES.has(operation.operation_type) ? "DELETED_DATA" : "CHANGED_DATA";
}

export interface OperationEffectGroup {
  effect: OperationEffect;
  operations: SchemaChangeOperationWithMigrationCount[];
}

/** The operations grouped by effect, the worst first, each group in the order the operations apply. */
export function groupOperationsByEffect(
  operations: SchemaChangeOperationWithMigrationCount[],
  failures: OperationFailures
): OperationEffectGroup[] {
  return OPERATION_EFFECTS.map((effect) => ({
    effect,
    operations: operations.filter(
      (operation) => getOperationEffect(operation, failures) === effect
    ),
  })).filter((group) => group.operations.length > 0);
}
