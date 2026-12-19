import { pluralize } from "@/shared/utils/string";

import type {
  InvalidOperation,
  SchemaChangeImpact,
  SchemaChangeOperationWithMigrationCount,
} from "@/entities/schema-changes/domain/model/schema-change";
import type { OperationEffect } from "@/entities/schema-changes/domain/model/schema-operation-effect";
import { DELETED_UNITS } from "@/entities/schema-changes/domain/model/staged-schema-change";
import { getInvalidOperationReason } from "@/entities/schema-changes/domain/rules/schema-operation";
import {
  countOperationFailedValidations,
  getDataEffect,
  getImpactValidations,
} from "@/entities/schema-changes/domain/rules/staged-schema-change";

/** What an operation of a past schema change did: failed, or the number of its migrations. */
export function getEffectWords(effect: OperationEffect, migrationCount: number): string {
  if (effect === "FAILED") return "failed";
  return migrationCount > 0 ? pluralize(migrationCount, "migration") : "no migration";
}

/** The reason that an operation of a staged schema change no longer fits the schema of the branch, if it does not. */
export function findInvalidOperation(
  operation: SchemaChangeOperationWithMigrationCount,
  impact: SchemaChangeImpact | null
): InvalidOperation | undefined {
  return impact?.invalid_operations.find(({ position }) => position === operation.position);
}

/** What an operation of a staged schema change would do, from the impact and its planned migrations. */
export function getPlannedEffectWords(
  effect: OperationEffect,
  operation: SchemaChangeOperationWithMigrationCount,
  impact: SchemaChangeImpact | null
): string {
  if (effect === "NO_DATA_CHANGE") return "would change no data";
  if (effect === "DATA_NOT_COUNTED") return "data impact unknown";
  if (effect === "NO_MIGRATION") return "no planned migration";
  if (effect === "FAILED") {
    const invalid = findInvalidOperation(operation, impact);
    if (invalid) return `no longer fits: ${getInvalidOperationReason(operation, invalid)}`;
    const failed = impact
      ? countOperationFailedValidations(getImpactValidations(impact), operation.position)
      : 0;
    return failed > 0 ? `${pluralize(failed, "validation")} would fail` : "would fail";
  }

  const { changedNodes, deleted, isLowerBound } = getDataEffect(operation.planned_migration_counts);
  if (effect === "DELETED_DATA") {
    const units = DELETED_UNITS.filter((unit) => deleted[unit] > 0);
    return units.length > 0
      ? `would delete ${operation.planned_migration_counts.some(({ kind_counts }) => kind_counts === null) ? "at least " : ""}${units.map((unit) => pluralize(deleted[unit], unit)).join(" and ")}`
      : "would delete data";
  }
  return changedNodes > 0
    ? `would change ${isLowerBound ? "at least " : ""}${pluralize(changedNodes, "object")}`
    : pluralize(operation.planned_migration_counts.length, "planned migration");
}
