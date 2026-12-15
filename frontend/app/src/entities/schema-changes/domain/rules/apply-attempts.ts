import {
  SchemaChangeApplicationStatus,
  SchemaChangeApplicationType,
  SchemaChangeImpactStatus,
} from "@/shared/api/graphql/generated/types";

import type {
  SchemaChangeImpact,
  SchemaChangeStep,
} from "@/entities/schema-changes/domain/model/schema-change";
import type { ApplyAttempt } from "@/entities/schema-changes/domain/model/staged-schema-change";
import { getNotAppliedMigrations } from "@/entities/schema-changes/domain/rules/merge-application";

const ENDED_WITHOUT_CHANGING: ReadonlySet<SchemaChangeApplicationStatus> = new Set([
  SchemaChangeApplicationStatus.REFUSED,
  SchemaChangeApplicationStatus.FAILED,
  SchemaChangeApplicationStatus.ROLLED_BACK,
]);

/**
 * Whether the impact is the one that refused an apply. An apply calculates the impact again as it
 * starts, so an impact calculated after the apply ended is a later calculation.
 */
function isImpactOfApply(impact: SchemaChangeImpact | null, step: SchemaChangeStep): boolean {
  return (
    !!impact &&
    impact.status === SchemaChangeImpactStatus.DONE &&
    Date.parse(impact.calculated_at) <= Date.parse(step.application.updated_at)
  );
}

/** The applies of a staged schema change that ended without changing the branch, the newest first. */
export function getApplyAttempts(
  steps: SchemaChangeStep[],
  impact: SchemaChangeImpact | null
): ApplyAttempt[] {
  return steps
    .filter(
      ({ application }) =>
        application.type === SchemaChangeApplicationType.APPLY &&
        ENDED_WITHOUT_CHANGING.has(application.status)
    )
    .map(
      (step): ApplyAttempt => ({
        id: step.id,
        status: step.application.status,
        at: step.application.at,
        error: step.application.error,
        migrations: getNotAppliedMigrations(step.migrations.items),
        failing_objects:
          step.application.status === SchemaChangeApplicationStatus.REFUSED
            ? isImpactOfApply(impact, step)
              ? "CURRENT_IMPACT"
              : "NO_LONGER_STORED"
            : null,
      })
    )
    .reverse();
}
