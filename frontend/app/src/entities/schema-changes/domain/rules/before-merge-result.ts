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
import { isFailedValidation } from "@/entities/schema-changes/domain/rules/staged-schema-change";

/** Where the check of a merge of the branch into the default branch stands. */
export type MergeCheckState =
  | "NOT_CHECKED"
  | "CHECKING"
  | "CHECK_FAILED"
  | "REFUSED"
  | "WOULD_FAIL"
  | "PARTLY_READ"
  | "PASSES";

/** Whether the view read every step and every data validation of the result. */
export function isEveryItemRead(result: BeforeMergeResult): boolean {
  return (
    result.steps.items.length >= result.steps.count &&
    result.data_validations.items.length >= result.data_validations.count
  );
}

/** Where the check stands; a result that the view did not read in full never passes, because an unread page can hold a failure. */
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
  return isEveryItemRead(result) ? "PASSES" : "PARTLY_READ";
}

/**
 * The validations of the steps and of the data changes that failed or could not run. Several
 * validations can name the same objects and the API gives no count of distinct objects, so the
 * views count validations.
 */
export function countResultFailedValidations(result: BeforeMergeResult): number {
  return (
    result.steps.items.reduce((total, step) => total + countStepFailedValidations(step), 0) +
    getFailedDataValidations(result).length
  );
}

export function countStepFailedValidations(step: BeforeMergeStep): number {
  return step.validations.items.filter(isFailedValidation).length;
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
  /** The schema changes of its side after it that the check did not check. */
  notCheckedAfter: number;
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

    return [
      {
        step: first,
        side,
        place: index + 1,
        total: isEveryStepRead ? ofSide.length : null,
        notCheckedAfter: ofSide
          .slice(index + 1)
          .filter(({ status }) => status === SchemaChangeStepStatus.NOT_CHECKED).length,
      },
    ];
  });
}

/** Whether the check checked the step: a step that the merge would refuse, or that comes after one, is not checked. */
export function isStepChecked(step: BeforeMergeStep): boolean {
  return (
    step.status !== SchemaChangeStepStatus.CONFLICT &&
    step.status !== SchemaChangeStepStatus.NOT_CHECKED
  );
}

/** The schema changes of the default branch that the merge would run on the objects that the branch created or changed. */
export interface MainChangesOnBranch {
  /** Their steps, in the order the merge runs them. */
  steps: BeforeMergeStep[];
  /** The steps that the check checked; the merge counts migrations for these only. */
  checkedCount: number;
  /** The migrations that the checked steps would run, as the result counts them. */
  migrationCount: number;
  /** The migrations of the checked steps that the result read, with their counts of changed and deleted data. */
  migrations: SchemaChangeMigration[];
  /** Whether the result read every migration of the checked steps, so that their effect on the data adds up. */
  isEveryMigrationRead: boolean;
}

/** The steps that run a schema change of the default branch on the objects that the branch created or changed. */
export function getMainChangesOnBranch(result: BeforeMergeResult): MainChangesOnBranch {
  const steps = result.steps.items
    .filter((step) => getStepSide(step) === "MAIN")
    .sort((a, b) => a.position - b.position);
  const checked = steps.filter(isStepChecked);
  return {
    steps,
    checkedCount: checked.length,
    migrationCount: checked.reduce((total, step) => total + step.migrations.count, 0),
    migrations: checked.flatMap((step) => step.migrations.items.map(({ migration }) => migration)),
    isEveryMigrationRead: checked.every(
      ({ migrations }) => migrations.items.length >= migrations.count
    ),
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
  /** The validations of its step that failed or could not run. */
  failedValidations: number;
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

  const notChecked: RevisionOnMain = { state: "NOT_CHECKED", step: null, failedValidations: 0 };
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
    failedValidations: countStepFailedValidations(step),
  };
}

export type OperationOnMainState = "NOT_CHECKED" | "WOULD_FAIL" | "LEFT_OUT" | "PASSES";

export interface OperationOnMain {
  state: OperationOnMainState;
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
  return operationResult(step, { leftOut, failedValidations, migrations });
}

type OperationEvidence = Omit<OperationOnMain, "state">;

export function indexStepOperations(step: BeforeMergeStep) {
  const evidence = new Map<number, OperationEvidence>();
  function at(position: number): OperationEvidence {
    const existing = evidence.get(position);
    if (existing) return existing;
    const entry: OperationEvidence = { leftOut: null, failedValidations: [], migrations: [] };
    evidence.set(position, entry);
    return entry;
  }
  for (const leftOut of step.left_out_operations) {
    at(leftOut.operation.position).leftOut ??= leftOut;
  }
  for (const validation of step.validations.items) {
    if (!isFailedValidation(validation)) continue;
    for (const position of new Set(validation.cause_positions))
      at(position).failedValidations.push(validation);
  }
  for (const { migration, causes } of step.migrations.items) {
    const seen = new Set<number>();
    for (const { position, cause } of causes) {
      if (seen.has(position)) continue;
      seen.add(position);
      at(position).migrations.push({ migration, cause });
    }
  }
  const empty: OperationEvidence = { leftOut: null, failedValidations: [], migrations: [] };
  return (position: number) => operationResult(step, evidence.get(position) ?? empty);
}

function operationResult(
  step: BeforeMergeStep,
  { leftOut, failedValidations, migrations }: OperationEvidence
): OperationOnMain {
  const state: OperationOnMainState = !isStepChecked(step)
    ? "NOT_CHECKED"
    : failedValidations.length > 0
      ? "WOULD_FAIL"
      : leftOut
        ? "LEFT_OUT"
        : "PASSES";

  return {
    state,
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

export interface StepStatusCount {
  status: SchemaChangeStepStatus;
  count: number;
}

const SIDE_STATUS_ORDER: SchemaChangeStepStatus[] = [
  SchemaChangeStepStatus.PASSES,
  SchemaChangeStepStatus.CONFLICT,
  SchemaChangeStepStatus.WOULD_FAIL,
  SchemaChangeStepStatus.SKIPPED,
  SchemaChangeStepStatus.NOT_CHECKED,
];

/** The steps of one side of the merge that the view read, counted by status, the passing ones first and the statuses with no step left out. */
export function countSideStepsByStatus(
  result: BeforeMergeResult,
  side: MergeStepSide
): { total: number; counts: StepStatusCount[] } {
  const ofSide = result.steps.items.filter((step) => getStepSide(step) === side);
  const counts = new Map<SchemaChangeStepStatus, number>();
  for (const { status } of ofSide) counts.set(status, (counts.get(status) ?? 0) + 1);
  const rank = (status: SchemaChangeStepStatus) => {
    const index = SIDE_STATUS_ORDER.indexOf(status);
    return index === -1 ? SIDE_STATUS_ORDER.length : index;
  };
  return {
    total: ofSide.length,
    counts: [...counts]
      .map(([status, count]) => ({ status, count }))
      .sort((a, b) => rank(a.status) - rank(b.status)),
  };
}

/** The step of the result that runs a schema change of the default branch on the branch, by the ID of that schema change. */
export function findMainChangeStep(
  result: BeforeMergeResult | null,
  schemaChangeId: string | null
): BeforeMergeStep | undefined {
  if (!result || !schemaChangeId) return undefined;
  return result.steps.items.find(
    (step) => getStepSide(step) === "MAIN" && step.schema_change?.id === schemaChangeId
  );
}
