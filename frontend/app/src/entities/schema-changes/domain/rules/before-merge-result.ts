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
  SchemaChangeMigration,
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
  if (
    statuses.includes(SchemaChangeStepStatus.WOULD_FAIL) ||
    result.data_validations.items.some(isFailedValidation)
  ) {
    return "WOULD_FAIL";
  }
  return "PASSES";
}

function countValidationFailingNodes(validations: BeforeMergeValidation[]): number {
  return validations
    .filter(isFailedValidation)
    .reduce((total, validation) => total + validation.failing_nodes.total, 0);
}

/** The objects that fail the validations of the steps and of the data changes, as each validation counts them. */
export function countResultFailingNodes(result: BeforeMergeResult): number {
  return (
    result.steps.items.reduce((total, step) => total + countStepFailingNodes(step), 0) +
    countValidationFailingNodes(result.data_validations.items)
  );
}

export function countStepFailingNodes(step: BeforeMergeStep): number {
  return countValidationFailingNodes(step.validations.items);
}

/** The data validations that did not pass: they failed, or could not run. */
export function getFailedDataValidations(result: BeforeMergeResult): BeforeMergeValidation[] {
  return result.data_validations.items.filter(isFailedValidation);
}

/** Which branch holds a schema change of the merge: the branch that merges, or the default branch. */
export type MergeStepSide = "BRANCH" | "MAIN";

/** Where the merge would stop on one side: the first schema change of that side that it would refuse or that would fail. */
export interface MergeStop {
  step: BeforeMergeStep;
  side: MergeStepSide;
  /** Its place among the schema changes of its side that the merge applies, from 1. */
  place: number;
  /** How many schema changes of its side the merge applies; null when the view did not read every step. */
  total: number | null;
  failingNodes: number;
  /** The schema changes of its side after it that the check did not check. */
  notCheckedAfter: number;
  /** The schema changes of its side after it that would fail too. */
  failingAfter: number;
}

const STOP_STATUSES: ReadonlySet<string> = new Set([
  SchemaChangeStepStatus.CONFLICT,
  SchemaChangeStepStatus.WOULD_FAIL,
]);

const STEP_SIDES: MergeStepSide[] = ["MAIN", "BRANCH"];

export function getStepSide(step: BeforeMergeStep): MergeStepSide {
  return step.direction === SchemaChangeStepDirection.DEFAULT_ON_BRANCH ? "MAIN" : "BRANCH";
}

/**
 * Where the merge would stop on each side, from the steps of the result: the first schema change
 * of the default branch, then of the branch, that the merge would refuse or that would fail. The
 * check plans each side on its own, so a refused schema change leaves unchecked only the ones after
 * it on its side.
 */
export function getMergeStops(result: BeforeMergeResult | null): MergeStop[] {
  if (!result || result.status !== SchemaChangeImpactStatus.DONE) return [];

  const steps = [...result.steps.items].sort((a, b) => a.position - b.position);
  const isEveryStepRead = steps.length >= result.steps.count;
  return STEP_SIDES.flatMap((side): MergeStop[] => {
    const ofSide = steps.filter((step) => getStepSide(step) === side);
    const index = ofSide.findIndex((step) => STOP_STATUSES.has(step.status));
    const first = ofSide[index];
    if (!first) return [];

    const after = ofSide.slice(index + 1);
    return [
      {
        step: first,
        side,
        place: index + 1,
        total: isEveryStepRead ? ofSide.length : null,
        failingNodes: countStepFailingNodes(first),
        notCheckedAfter: after.filter(({ status }) => status === SchemaChangeStepStatus.NOT_CHECKED)
          .length,
        failingAfter: after.filter(({ status }) => STOP_STATUSES.has(status)).length,
      },
    ];
  });
}

/** The schema changes of the default branch that the merge would run on the objects of the branch. */
export interface MainChangesOnBranch {
  /** Their steps, in the order the merge runs them. */
  steps: BeforeMergeStep[];
  /** The migrations that the steps would run, as the result counts them. */
  migrationCount: number;
  /** The migrations that the result read, with their counts of changed and deleted data. */
  migrations: SchemaChangeMigration[];
  /** Whether the result holds steps on a page that the view did not read. */
  isPartial: boolean;
}

/** The steps that run a schema change of the default branch on the objects that came from the branch. */
export function getMainChangesOnBranch(result: BeforeMergeResult): MainChangesOnBranch {
  const steps = result.steps.items
    .filter((step) => getStepSide(step) === "MAIN")
    .sort((a, b) => a.position - b.position);
  return {
    steps,
    migrationCount: steps.reduce((total, step) => total + step.migrations.count, 0),
    migrations: steps.flatMap((step) => step.migrations.items.map(({ migration }) => migration)),
    isPartial: result.steps.items.length < result.steps.count,
  };
}

type Revision = Pick<SchemaChangeSummary, "id" | "status">;

/** The step of a revision of the branch, which names the schema change by its ID. */
function findRevisionStep(
  result: BeforeMergeResult,
  revision: Revision
): BeforeMergeStep | null | undefined {
  const step = result.steps.items.find(({ schema_change: change }) => change?.id === revision.id);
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

/** The schema change of the branch that a step applies, as the history lists it. */
export function findListedRevision(
  step: BeforeMergeStep,
  changes: SchemaChangeSummary[]
): SchemaChangeSummary | undefined {
  const changeId = step.schema_change?.id;
  return changeId ? changes.find(({ id }) => id === changeId) : undefined;
}
