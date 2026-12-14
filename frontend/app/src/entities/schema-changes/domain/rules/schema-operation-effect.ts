import {
  SchemaChangeValidationResult,
  SchemaOperationType,
} from "@/shared/api/graphql/generated/types";

import type {
  SchemaChangeOperation,
  SchemaChangeOperationWithMigrationCount,
  SchemaChangeValidation,
} from "@/entities/schema-changes/domain/model/schema-change";
import {
  OPERATION_EFFECTS,
  type OperationEffect,
} from "@/entities/schema-changes/domain/model/schema-operation-effect";

// A schema path reads "schema/<kind>/<attribute or relationship>/<property>".
const SCHEMA_PATH_KIND_INDEX = 1;
const SCHEMA_PATH_ELEMENT_INDEX = 2;

const REMOVAL_TYPES: ReadonlySet<SchemaOperationType> = new Set([
  SchemaOperationType.NODE_REMOVE,
  SchemaOperationType.ELEMENT_REMOVE,
]);

const FAILED_RESULTS: ReadonlySet<SchemaChangeValidationResult> = new Set([
  SchemaChangeValidationResult.FAILED,
  SchemaChangeValidationResult.ERROR,
]);

/** The schema paths of the validations that failed or could not run. */
export function getFailedValidationPaths(validations: SchemaChangeValidation[]): string[] {
  return validations
    .filter((validation) => FAILED_RESULTS.has(validation.result))
    .map((validation) => validation.path);
}

/** Whether a schema path names the kind of the operation, and its attribute or relationship when it has one. */
export function isOperationOnPath(operation: SchemaChangeOperation, path: string): boolean {
  const parts = path.split("/");
  if (parts[SCHEMA_PATH_KIND_INDEX] !== operation.kind) return false;
  return !operation.element_name || parts[SCHEMA_PATH_ELEMENT_INDEX] === operation.element_name;
}

export function getOperationEffect(
  operation: SchemaChangeOperationWithMigrationCount,
  failedValidationPaths: string[]
): OperationEffect {
  if (
    operation.has_failed_migration ||
    failedValidationPaths.some((path) => isOperationOnPath(operation, path))
  ) {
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
  failedValidationPaths: string[]
): OperationEffectGroup[] {
  return OPERATION_EFFECTS.map((effect) => ({
    effect,
    operations: operations.filter(
      (operation) => getOperationEffect(operation, failedValidationPaths) === effect
    ),
  })).filter((group) => group.operations.length > 0);
}
