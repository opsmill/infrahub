import {
  SchemaChangeApplicationStatus,
  type SchemaChangeApplicationType,
  SchemaChangeStepStatus,
} from "@/shared/api/graphql/generated/types";

import type {
  Page,
  SchemaChangeStep,
  SchemaChangeValidation,
} from "@/entities/schema-changes/domain/model/schema-change";

const NOT_RUN_STATUSES: ReadonlySet<SchemaChangeStepStatus> = new Set([
  SchemaChangeStepStatus.WAITING,
  SchemaChangeStepStatus.NOT_REACHED,
  SchemaChangeStepStatus.SKIPPED,
]);

export interface StepError {
  step: SchemaChangeStep;
  error: string;
}

/** The last step that has an error, or whose load or merge has one, with that error. */
export function getFailedStep(steps: SchemaChangeStep[]): StepError | null {
  for (const step of [...steps].reverse()) {
    const error = step.error ?? step.application.error;
    if (error) return { step, error };
  }
  return null;
}

export function getRunningStep(steps: SchemaChangeStep[]): SchemaChangeStep | null {
  return steps.find((step) => step.status === SchemaChangeStepStatus.RUNNING) ?? null;
}

/**
 * Whether the step changed the schema of its branch: it ran, and its load, merge or rebase applied.
 * A refused, failed or rolled back merge left the data as it was, so it does not count.
 */
function isAppliedStep(step: SchemaChangeStep): boolean {
  return (
    !NOT_RUN_STATUSES.has(step.status) &&
    step.application.status === SchemaChangeApplicationStatus.APPLIED
  );
}

/** The branches whose data the applied steps ran on, in the order of the steps. */
export function getDataBranches(steps: SchemaChangeStep[]): string[] {
  return [...new Set(steps.filter(isAppliedStep).map((step) => step.application.branch))];
}

/** How many applied loads, merges and rebases hold the steps, in the order each type first appears. */
export function countApplicationsByType(
  steps: SchemaChangeStep[]
): Array<{ type: SchemaChangeApplicationType; count: number }> {
  const counts = new Map<SchemaChangeApplicationType, number>();
  for (const step of steps.filter(isAppliedStep)) {
    counts.set(step.application.type, (counts.get(step.application.type) ?? 0) + 1);
  }
  return [...counts].map(([type, count]) => ({ type, count }));
}

/** The migrations of every step, or null when the page holds only some of the steps. */
export function countStepMigrations(steps: Page<SchemaChangeStep>): number | null {
  if (steps.items.length < steps.count) return null;
  return steps.items.reduce((total, step) => total + step.migrations.count, 0);
}

/** The validations of every step and of the merges that hold them. */
export function getStepValidations(steps: SchemaChangeStep[]): SchemaChangeValidation[] {
  return steps.flatMap((step) => [
    ...step.validations.items,
    ...step.application.final_validations.items,
  ]);
}

/** Whether a validation of the step, or of the merge that holds it, lists a node that fails it. */
export function hasFailingNodes(step: SchemaChangeStep): boolean {
  return getStepValidations([step]).some((validation) => validation.failing_nodes.total > 0);
}
