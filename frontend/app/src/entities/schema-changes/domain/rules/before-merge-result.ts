import {
  SchemaChangeImpactStatus,
  SchemaChangeStatus,
  SchemaChangeStepDirection,
  SchemaChangeStepStatus,
} from "@/shared/api/graphql/generated/types";

import type {
  BeforeMergeResult,
  BeforeMergeStep,
  BeforeMergeValidation,
} from "@/entities/schema-changes/domain/model/before-merge-result";
import type {
  LeftOutOperation,
  SchemaChangeSummary,
} from "@/entities/schema-changes/domain/model/schema-change";
import type { MigrationItem } from "@/entities/schema-changes/domain/rules/schema-change-history";
import {
  countOperationFailingNodes,
  isFailedValidation,
} from "@/entities/schema-changes/domain/rules/staged-schema-change";

/** Where the check of a merge of the branch into the default branch stands. */
export type MergeCheckState =
  | "NOT_CHECKED"
  | "CHECKING"
  | "CHECK_FAILED"
  | "REFUSED"
  | "WOULD_FAIL"
  | "PASSES";

export function getMergeCheckState(result: BeforeMergeResult | null): MergeCheckState {
  if (!result) return "NOT_CHECKED";
  if (result.status === SchemaChangeImpactStatus.RUNNING) return "CHECKING";
  if (result.status === SchemaChangeImpactStatus.FAILED) return "CHECK_FAILED";

  const statuses = result.steps.items.map((step) => step.status);
  if (result.refusals.length > 0 || statuses.includes(SchemaChangeStepStatus.CONFLICT)) {
    return "REFUSED";
  }
  if (statuses.includes(SchemaChangeStepStatus.WOULD_FAIL)) return "WOULD_FAIL";
  return "PASSES";
}

/** The objects that fail the validations of the steps, as each validation counts them. */
export function countResultFailingNodes(result: BeforeMergeResult): number {
  return result.steps.items.reduce((total, step) => total + countStepFailingNodes(step), 0);
}

export function countStepFailingNodes(step: BeforeMergeStep): number {
  return step.validations.items
    .filter(isFailedValidation)
    .reduce((total, validation) => total + validation.failing_nodes.total, 0);
}

/** Where the merge would stop: the first schema change of the branch that it would refuse or that would fail. */
export interface MergeStop {
  step: BeforeMergeStep;
  /** Its place among the schema changes of the branch that the merge applies, from 1. */
  place: number;
  /** How many schema changes of the branch the merge applies; null when the view did not read every step. */
  total: number | null;
  failingNodes: number;
  /** The schema changes after it that the check did not check. */
  notCheckedAfter: number;
  /** The schema changes after it that would fail too. */
  failingAfter: number;
}

const STOP_STATUSES: ReadonlySet<string> = new Set([
  SchemaChangeStepStatus.CONFLICT,
  SchemaChangeStepStatus.WOULD_FAIL,
]);

/**
 * The first schema change of the branch that the merge would refuse or that would fail, from the
 * steps of the result. Null when none of the steps read is one, or when the first such step runs
 * a schema change of the default branch on the branch.
 */
export function getMergeStop(result: BeforeMergeResult | null): MergeStop | null {
  if (!result || result.status !== SchemaChangeImpactStatus.DONE) return null;

  const steps = [...result.steps.items].sort((a, b) => a.position - b.position);
  const first = steps.find((step) => STOP_STATUSES.has(step.status));
  if (!first || first.direction !== SchemaChangeStepDirection.BRANCH_ON_DEFAULT) return null;

  const ofBranch = steps.filter(
    (step) => step.direction === SchemaChangeStepDirection.BRANCH_ON_DEFAULT
  );
  const index = ofBranch.indexOf(first);
  const after = ofBranch.slice(index + 1);
  const isEveryStepRead = steps.length >= result.steps.count;
  return {
    step: first,
    place: index + 1,
    total: isEveryStepRead ? ofBranch.length : null,
    failingNodes: countStepFailingNodes(first),
    notCheckedAfter: after.filter((step) => step.status === SchemaChangeStepStatus.NOT_CHECKED)
      .length,
    failingAfter: after.filter((step) => STOP_STATUSES.has(step.status)).length,
  };
}

type Revision = Pick<SchemaChangeSummary, "id" | "version" | "status"> & { branch: string };

/**
 * The step of a revision of the branch. A step names the schema change by its ID, and also by its
 * branch and version, which identify an applied schema change on its branch as well.
 */
function findRevisionStep(
  result: BeforeMergeResult,
  revision: Revision
): BeforeMergeStep | null | undefined {
  const step = result.steps.items.find(
    ({ schema_change: change }) =>
      !!change &&
      (change.id === revision.id ||
        (change.branch === revision.branch &&
          change.version !== null &&
          change.version === revision.version))
  );
  if (step) return step;
  // A step on a page that the view did not read can belong to the revision.
  return result.steps.items.length < result.steps.count ? undefined : null;
}

/** Where one revision of the branch stands in the check of the merge into the default branch. */
export type RevisionOnMainState =
  | "CHECKING"
  | "NOT_CHECKED"
  | "REFUSED"
  | "WOULD_FAIL"
  | "LEFT_OUT"
  | "PASSES";

export interface RevisionOnMain {
  state: RevisionOnMainState;
  /** The step of the revision in the result; null when the result has none. */
  step: BeforeMergeStep | null;
  failingNodes: number;
}

const STEP_STATE: Partial<Record<SchemaChangeStepStatus, RevisionOnMainState>> = {
  [SchemaChangeStepStatus.WOULD_FAIL]: "WOULD_FAIL",
  [SchemaChangeStepStatus.PASSES]: "PASSES",
  [SchemaChangeStepStatus.SKIPPED]: "LEFT_OUT",
  [SchemaChangeStepStatus.CONFLICT]: "REFUSED",
};

/**
 * What the merge into the default branch would do with a revision of the branch. Null when the
 * revision is not part of a merge, as a staged one is, or when the view did not read its step.
 */
export function getRevisionOnMain(
  result: BeforeMergeResult | null,
  revision: Revision
): RevisionOnMain | null {
  if (revision.status !== SchemaChangeStatus.APPLIED) return null;

  const notChecked: RevisionOnMain = { state: "NOT_CHECKED", step: null, failingNodes: 0 };
  if (!result || result.status === SchemaChangeImpactStatus.FAILED) return notChecked;
  if (result.status === SchemaChangeImpactStatus.RUNNING) {
    return { ...notChecked, state: "CHECKING" };
  }

  const step = findRevisionStep(result, revision);
  if (step === undefined) return null;
  if (step === null) return notChecked;
  return {
    state: STEP_STATE[step.status] ?? "NOT_CHECKED",
    step,
    failingNodes: countStepFailingNodes(step),
  };
}

export type OperationOnMainState = "NOT_CHECKED" | "WOULD_FAIL" | "LEFT_OUT" | "PASSES";

export interface OperationOnMain {
  state: OperationOnMainState;
  failingNodes: number;
  /** The validations that the operation caused and that would fail or could not run. */
  failedValidations: BeforeMergeValidation[];
  leftOut: LeftOutOperation | null;
  /** The migrations that the operation would start on the default branch. */
  migrations: MigrationItem[];
}

/** What the merge would do with one operation of a revision, from the step of that revision. */
export function getOperationOnMain(step: BeforeMergeStep, position: number): OperationOnMain {
  const leftOut =
    step.left_out_operations.find(({ operation }) => operation.position === position) ?? null;
  const failedValidations = step.validations.items.filter(
    (validation) => isFailedValidation(validation) && validation.cause_positions.includes(position)
  );
  const migrations = step.migrations.items.flatMap(({ migration, causes }) => {
    const cause = causes.find((item) => item.position === position);
    return cause ? [{ migration, cause: cause.cause }] : [];
  });
  const isStepChecked =
    step.status !== SchemaChangeStepStatus.CONFLICT &&
    step.status !== SchemaChangeStepStatus.NOT_CHECKED;

  const state: OperationOnMainState = !isStepChecked
    ? "NOT_CHECKED"
    : failedValidations.length > 0
      ? "WOULD_FAIL"
      : leftOut
        ? "LEFT_OUT"
        : "PASSES";

  return {
    state,
    failingNodes: countOperationFailingNodes(step.validations.items, position),
    failedValidations,
    leftOut,
    migrations,
  };
}

/** The schema change of the branch that a step applies, as the history lists it: by its ID, or by its version. */
export function findListedRevision(
  step: BeforeMergeStep,
  changes: SchemaChangeSummary[],
  branchName: string
): SchemaChangeSummary | undefined {
  const change = step.schema_change;
  if (!change) return undefined;
  return changes.find(
    ({ id, version }) =>
      id === change.id ||
      (change.branch === branchName && change.version !== null && version === change.version)
  );
}
