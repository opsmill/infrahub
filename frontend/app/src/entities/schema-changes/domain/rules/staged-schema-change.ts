import {
  SchemaChangeApplicationStatus,
  SchemaChangeApplicationType,
  SchemaChangeImpactStatus,
  SchemaChangeStatus,
  SchemaChangeStepStatus,
  SchemaChangeValidationResult,
} from "@/shared/api/graphql/generated/types";

import type {
  ImpactStep,
  MigrationCounts,
  SchemaChangeDetail,
  SchemaChangeImpact,
  SchemaChangeMigration,
  SchemaChangeStep,
  SchemaChangeValidation,
} from "@/entities/schema-changes/domain/model/schema-change";
import type {
  DataEffect,
  DeletedUnit,
  StagedApply,
  StagedState,
  StagedStateInput,
} from "@/entities/schema-changes/domain/model/staged-schema-change";
import { isImpactPending } from "@/entities/schema-changes/domain/rules/impact-calculation";
import { getStepValidations } from "@/entities/schema-changes/domain/rules/schema-change-summary";
import {
  getOperationFailures,
  NO_OPERATION_FAILURES,
  type OperationFailures,
} from "@/entities/schema-changes/domain/rules/schema-operation-effect";

export function hasCalculatedImpact(
  impact: SchemaChangeImpact | null
): impact is SchemaChangeImpact {
  return (
    impact?.status === SchemaChangeImpactStatus.DONE &&
    impact.invalid_operations.length === 0 &&
    !impact.schema_error &&
    impact.steps.items.length > 0
  );
}

export function isFailedApplyStatus(status: SchemaChangeApplicationStatus): boolean {
  return (
    status === SchemaChangeApplicationStatus.FAILED ||
    status === SchemaChangeApplicationStatus.REFUSED ||
    status === SchemaChangeApplicationStatus.ROLLED_BACK
  );
}

const FAILED_RESULTS: ReadonlySet<SchemaChangeValidationResult> = new Set([
  SchemaChangeValidationResult.FAILED,
  SchemaChangeValidationResult.ERROR,
]);

// The migrations whose deleted count is of objects or of peers; every other migration deletes attribute values.
const DELETED_UNIT_BY_MIGRATION: Record<string, DeletedUnit> = {
  "node.remove": "object",
  "node.relationship.remove": "peer",
};
const NODE_REMOVE_MIGRATION = "node.remove";

/** The applies of a staged schema change, from the steps that record them. */
export function getStagedApplies(steps: SchemaChangeStep[]): StagedApply[] {
  return steps
    .filter((step) => step.application.type === SchemaChangeApplicationType.APPLY)
    .map(({ application }) => ({
      status: application.status,
      at: application.at,
      updated_at: application.updated_at,
      error: application.error,
    }));
}

/**
 * The last apply when it ended without applying and no impact was calculated after it ended. An
 * apply calculates the impact again while it runs, so only an impact calculated after its end is a
 * recalculation.
 */
export function getFailedApply({ impact, applies }: StagedStateInput): StagedApply | null {
  const last = applies.at(-1);
  if (!last || !isFailedApplyStatus(last.status)) return null;
  if (impact && Date.parse(impact.calculated_at) > Date.parse(last.updated_at)) return null;
  return last;
}

export function getStagedState(input: StagedStateInput): StagedState {
  const { impact, applies } = input;
  if (applies.at(-1)?.status === SchemaChangeApplicationStatus.RUNNING) return "APPLYING";
  if (getFailedApply(input)) return "APPLY_FAILED";
  if (!impact) return "NOT_CALCULATED";
  if (isImpactPending(impact.status)) return "CALCULATING";
  if (impact.status === SchemaChangeImpactStatus.FAILED) return "IMPACT_FAILED";
  if (impact.invalid_operations.length > 0 || impact.schema_error) return "INVALID";
  if (impact.out_of_date) return "OUT_OF_DATE";
  if (impact.steps.items.some((step) => step.status === SchemaChangeStepStatus.WOULD_FAIL)) {
    return "WOULD_FAIL";
  }
  return "READY";
}

/** Whether the state changes on its own, so the page reads it again until it settles. */
export function isStagedStateRunning(state: StagedState): boolean {
  return state === "APPLYING" || state === "CALCULATING";
}

export function getImpactValidations(impact: SchemaChangeImpact): SchemaChangeValidation[] {
  return impact.steps.items.flatMap((step) => step.validations.items);
}

export function getImpactMigrations(impact: SchemaChangeImpact): SchemaChangeMigration[] {
  return impact.steps.items.flatMap((step) => step.migrations.items);
}

/** The planned migrations of every step of the impact, read or not. */
export function countImpactMigrations(impact: SchemaChangeImpact): number {
  return impact.steps.items.reduce((total, step) => total + step.migrations.count, 0);
}

/** Whether a validation failed or could not run. */
export function isFailedValidation(validation: SchemaChangeValidation): boolean {
  return FAILED_RESULTS.has(validation.result);
}

/**
 * The validations of the impact that failed or could not run. Several validations can name the same
 * objects and the API gives no count of distinct objects, so the views count validations.
 */
export function getFailedImpactValidations(impact: SchemaChangeImpact): SchemaChangeValidation[] {
  return getImpactValidations(impact).filter(isFailedValidation);
}

/** The validations caused by an operation that failed or could not run. */
export function countOperationFailedValidations(
  validations: SchemaChangeValidation[],
  position: number
): number {
  return validations.filter(
    (validation) => isFailedValidation(validation) && validation.cause_positions.includes(position)
  ).length;
}

export function getDeletedUnit(migrationName: string): DeletedUnit {
  return DELETED_UNIT_BY_MIGRATION[migrationName] ?? "value";
}

/**
 * What planned migrations would do to the data. Several migrations often change the same nodes of
 * a kind, so the largest count for that kind is a lower bound on distinct changed nodes.
 */
export function getDataEffect(migrations: MigrationCounts[]): DataEffect {
  let isLowerBound = false;
  const changedByKind = new Map<string, number>();
  const deleted: DataEffect["deleted"] = { object: 0, value: 0, peer: 0 };

  for (const migration of migrations) {
    if (migration.kind_counts === null) isLowerBound = true;
    for (const count of migration.kind_counts ?? []) {
      deleted[getDeletedUnit(migration.migration_name)] += count.deleted_count;
      if (migration.migration_name !== NODE_REMOVE_MIGRATION) {
        if (count.node_count > 0 && (changedByKind.get(count.kind) ?? 0) > 0) isLowerBound = true;
        changedByKind.set(
          count.kind,
          Math.max(changedByKind.get(count.kind) ?? 0, count.node_count)
        );
      }
    }
  }

  const changedNodes = [...changedByKind.values()].reduce((total, count) => total + count, 0);
  return { changedNodes, deleted, isLowerBound };
}

/** The steps of the impact that ran validations, which hold the objects that would fail. */
export function getImpactValidationSteps(impact: SchemaChangeImpact | null): ImpactStep[] {
  return impact?.steps.items.filter((step) => step.validations.count > 0) ?? [];
}

/** The state of a staged schema change, or null for a schema change that is not staged. */
export function getStagedStateOf(change: SchemaChangeDetail | undefined): StagedState | null {
  if (change?.status !== SchemaChangeStatus.STAGED) return null;
  return getStagedState({ impact: change.impact, applies: getStagedApplies(change.steps.items) });
}

/** The steps that record an apply of the staged schema change, in the order they started. */
export function getApplySteps(change: SchemaChangeDetail): SchemaChangeStep[] {
  return change.steps.items.filter(
    (step) => step.application.type === SchemaChangeApplicationType.APPLY
  );
}

/** The operations that a failed validation marks as failed, and those of a staged schema change that no longer fit. */
export function getSchemaChangeFailures(change: SchemaChangeDetail): OperationFailures {
  if (change.status !== SchemaChangeStatus.STAGED)
    return getOperationFailures(getStepValidations(change.steps.items));
  if (!change.impact) return NO_OPERATION_FAILURES;

  const impactFailures = getOperationFailures(getImpactValidations(change.impact));
  return {
    positions: [
      ...impactFailures.positions,
      ...change.impact.invalid_operations.map(({ position }) => position),
    ],
  };
}

/** What the task that a request on the staged schema change starts changes once it records its work. */
export function getStagedProgressMark(change: SchemaChangeDetail, state: StagedState): string {
  return `${state} ${change.impact?.id ?? ""} ${change.impact?.calculated_at ?? ""}`;
}
