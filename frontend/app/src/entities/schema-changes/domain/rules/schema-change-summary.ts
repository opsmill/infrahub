import {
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

/** The error of the last step that has one, or of its load or merge. */
export function getSchemaChangeError(steps: SchemaChangeStep[]): string | null {
  for (const step of [...steps].reverse()) {
    const error = step.error ?? step.application.error;
    if (error) return error;
  }
  return null;
}

/** The branches whose data the steps ran on, in the order of the steps. */
export function getDataBranches(steps: SchemaChangeStep[]): string[] {
  return [
    ...new Set(
      steps
        .filter((step) => !NOT_RUN_STATUSES.has(step.status))
        .map((step) => step.application.branch)
    ),
  ];
}

/** How many loads, merges and rebases hold the steps, in the order each type first appears. */
export function countApplicationsByType(
  steps: SchemaChangeStep[]
): Array<{ type: SchemaChangeApplicationType; count: number }> {
  const counts = new Map<SchemaChangeApplicationType, number>();
  for (const step of steps) {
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
