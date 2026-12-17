import {
  SchemaChangeApplicationStatus,
  SchemaChangeApplicationType,
  SchemaChangeImpactStatus,
  SchemaChangeMigrationStatus,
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
import { getStepValidations } from "@/entities/schema-changes/domain/rules/schema-change-summary";
import {
  getOperationFailures,
  type OperationFailures,
} from "@/entities/schema-changes/domain/rules/schema-operation-effect";

const ENDED_WITHOUT_APPLYING: ReadonlySet<SchemaChangeApplicationStatus> = new Set([
  SchemaChangeApplicationStatus.FAILED,
  SchemaChangeApplicationStatus.REFUSED,
  SchemaChangeApplicationStatus.ROLLED_BACK,
]);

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
  if (!last || !ENDED_WITHOUT_APPLYING.has(last.status)) return null;
  if (impact && Date.parse(impact.calculated_at) > Date.parse(last.updated_at)) return null;
  return last;
}

export function getStagedState(input: StagedStateInput): StagedState {
  const { impact, applies } = input;
  if (applies.at(-1)?.status === SchemaChangeApplicationStatus.RUNNING) return "APPLYING";
  if (getFailedApply(input)) return "APPLY_FAILED";
  if (!impact) return "NOT_CALCULATED";
  if (impact.status === SchemaChangeImpactStatus.RUNNING) return "CALCULATING";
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

// The API says that an impact running for longer than 30 minutes did not finish; a running apply is given the same time.
export const STAGED_WORK_RUNNING_LIMIT_MS = 30 * 60 * 1000;

/**
 * Whether the staged schema change runs an apply or a calculation of its impact that can still end on
 * its own, so the page reads it again; after the limit, the work did not finish and the page stops.
 */
export function isStagedWorkInProgress(input: StagedStateInput, now: number): boolean {
  const state = getStagedState(input);
  const since =
    state === "APPLYING"
      ? input.applies.at(-1)?.at
      : state === "CALCULATING"
        ? input.impact?.calculated_at
        : undefined;
  return since !== undefined && now - Date.parse(since) < STAGED_WORK_RUNNING_LIMIT_MS;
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

/** The nodes that fail a validation of the impact, as each validation counts them. */
export function countFailingNodes(impact: SchemaChangeImpact): number {
  return getImpactValidations(impact)
    .filter(isFailedValidation)
    .reduce((total, validation) => total + validation.failing_nodes.total, 0);
}

/** The nodes that fail the validations caused by an operation, as each validation counts them. */
export function countOperationFailingNodes(
  validations: SchemaChangeValidation[],
  position: number
): number {
  return validations
    .filter(
      (validation) =>
        isFailedValidation(validation) && validation.cause_positions.includes(position)
    )
    .reduce((total, validation) => total + validation.failing_nodes.total, 0);
}

export function getDeletedUnit(migrationName: string): DeletedUnit {
  return DELETED_UNIT_BY_MIGRATION[migrationName] ?? "value";
}

/**
 * What planned migrations would do to the data. Several migrations often change the same nodes of
 * a kind, so the changed nodes of a kind are those of the migration that changes the most of them.
 */
export function getDataEffect(migrations: MigrationCounts[]): DataEffect {
  const changedByKind = new Map<string, number>();
  const deleted: DataEffect["deleted"] = { object: 0, value: 0, peer: 0 };

  for (const migration of migrations) {
    for (const count of migration.kind_counts ?? []) {
      deleted[getDeletedUnit(migration.migration_name)] += count.deleted_count;
      if (migration.migration_name !== NODE_REMOVE_MIGRATION) {
        changedByKind.set(
          count.kind,
          Math.max(changedByKind.get(count.kind) ?? 0, count.node_count)
        );
      }
    }
  }

  const changedNodes = [...changedByKind.values()].reduce((total, count) => total + count, 0);
  return { changedNodes, deleted };
}

/** How many migrations of a running apply ended, out of every migration it runs. */
export function getApplyProgress(migrations: { count: number; items: SchemaChangeMigration[] }) {
  return {
    done: migrations.items.filter(
      (migration) => migration.status === SchemaChangeMigrationStatus.APPLIED
    ).length,
    total: migrations.count,
  };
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
  const stepFailures = getOperationFailures(getStepValidations(change.steps.items));
  if (!change.impact) return stepFailures;

  const impactFailures = getOperationFailures(getImpactValidations(change.impact));
  return {
    positions: [
      ...stepFailures.positions,
      ...impactFailures.positions,
      ...change.impact.invalid_operations.map(({ position }) => position),
    ],
    paths: [...stepFailures.paths, ...impactFailures.paths],
  };
}

/** What the task that a request on the staged schema change starts changes once it records its work. */
export function getStagedProgressMark(change: SchemaChangeDetail, state: StagedState): string {
  return `${state} ${change.impact?.calculated_at ?? ""}`;
}
