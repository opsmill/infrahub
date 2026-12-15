import {
  SchemaChangeApplicationStatus,
  SchemaChangeMigrationStatus,
  SchemaChangeStepDirection,
  SchemaChangeStepStatus,
} from "@/shared/api/graphql/generated/types";

import type {
  MergeApplication,
  MergeApplicationStep,
} from "@/entities/schema-changes/domain/model/merge-application";
import type {
  SchemaChangeMigration,
  SchemaChangeSummary,
} from "@/entities/schema-changes/domain/model/schema-change";
import { isFailedValidation } from "@/entities/schema-changes/domain/rules/staged-schema-change";

/** Where a merge that did not change the default branch stopped. */
export type MergeAttemptPlace = "BEFORE_FIRST_WRITE" | "FINAL_CHECK" | "MIGRATION";

// The statuses that a migration of an attempt ends with when the attempt did not apply it.
const NOT_APPLIED_MIGRATION_STATUSES: ReadonlySet<SchemaChangeMigrationStatus> = new Set([
  SchemaChangeMigrationStatus.FAILED,
  SchemaChangeMigrationStatus.CANCELLED,
  SchemaChangeMigrationStatus.ROLLED_BACK,
]);

/** Whether the views show the last merge: one that ended without changing the default branch. */
export function isMergeAttemptShown(
  application: MergeApplication | null | undefined
): application is MergeApplication {
  return (
    !!application &&
    application.status !== SchemaChangeApplicationStatus.APPLIED &&
    application.status !== SchemaChangeApplicationStatus.RUNNING
  );
}

/** Whether a check of the merge ran after the last merge that did not change the default branch ended. */
export function isCheckedAfterAttempt(
  checkedAt: string | null | undefined,
  application: MergeApplication | null | undefined
): boolean {
  return (
    !!checkedAt &&
    isMergeAttemptShown(application) &&
    Date.parse(checkedAt) > Date.parse(application.updated_at)
  );
}

/** The step of the merge that failed, which stopped it. */
export function getFailedStep(application: MergeApplication): MergeApplicationStep | null {
  return (
    application.steps.items.find((step) => step.status === SchemaChangeStepStatus.FAILED) ?? null
  );
}

/** The failing objects of the final check, as each failed validation counts them. */
export function countFinalCheckFailingObjects(application: MergeApplication): number {
  return application.final_validations.items
    .filter(isFailedValidation)
    .reduce((total, validation) => total + validation.failing_nodes.total, 0);
}

/**
 * Where the merge stopped. A refused merge stopped before it wrote anything; a rolled back one
 * stopped in a migration of a step or in the final check that runs after the last step.
 */
export function getMergeAttemptPlace(application: MergeApplication): MergeAttemptPlace | null {
  if (application.status === SchemaChangeApplicationStatus.REFUSED) return "BEFORE_FIRST_WRITE";
  if (getFailedStep(application)) return "MIGRATION";
  if (application.final_validations.items.some(isFailedValidation)) return "FINAL_CHECK";
  return null;
}

/** How many steps of the merge ended with each status, in the order the statuses first appear. */
export function countStepsByStatus(
  application: MergeApplication
): { status: SchemaChangeStepStatus; count: number }[] {
  const counts = new Map<SchemaChangeStepStatus, number>();
  for (const { status } of application.steps.items) {
    counts.set(status, (counts.get(status) ?? 0) + 1);
  }
  return [...counts].map(([status, count]) => ({ status, count }));
}

/** The migrations of an attempt that it did not apply: failed, cancelled or rolled back. */
export function getNotAppliedMigrations(
  migrations: SchemaChangeMigration[]
): SchemaChangeMigration[] {
  return migrations.filter((migration) => NOT_APPLIED_MIGRATION_STATUSES.has(migration.status));
}

type Revision = Pick<SchemaChangeSummary, "id" | "version">;

/**
 * The step of the merge that applies a revision of the branch to the default branch: by the ID of
 * the revision, or by its branch and version.
 */
export function findRevisionMergeStep(
  application: MergeApplication,
  revision: Revision,
  branchName: string
): MergeApplicationStep | null {
  return (
    application.steps.items.find(
      ({ direction, schema_change: change }) =>
        direction === SchemaChangeStepDirection.BRANCH_ON_DEFAULT &&
        !!change &&
        (change.id === revision.id ||
          (change.branch === branchName &&
            change.version !== null &&
            change.version === revision.version))
    ) ?? null
  );
}
