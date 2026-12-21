import type {
  BeforeMergeResult,
  BeforeMergeStep,
} from "@/entities/schema-changes/domain/model/before-merge-result";
import type { SchemaChangeOperation } from "@/entities/schema-changes/domain/model/schema-change";
import {
  getStepSide,
  indexStepOperations,
  type MergeStepSide,
  type OperationOnMain,
} from "@/entities/schema-changes/domain/rules/before-merge-result";
import { getDataEffect } from "@/entities/schema-changes/domain/rules/staged-schema-change";

/** The outcomes of the operations in both directions, from the worst to the mildest. */
export const MERGE_OUTCOMES = [
  "WOULD_FAIL",
  "WOULD_DELETE_DATA",
  "WOULD_CHANGE_DATA",
  "DATA_NOT_COUNTED",
  "NO_DATA_CHANGE",
  "NOT_CHECKED",
] as const;

export type MergeOutcome = (typeof MERGE_OUTCOMES)[number];

/**
 * What the merge would do with one operation. A left-out operation counts as not checked, because
 * the merge does not run it.
 */
export function getOperationOutcome(onMain: OperationOnMain): MergeOutcome {
  switch (onMain.state) {
    case "WOULD_FAIL":
      return "WOULD_FAIL";
    case "NOT_CHECKED":
    case "LEFT_OUT":
      return "NOT_CHECKED";
    case "PASSES": {
      const migrations = onMain.migrations.map(({ migration }) => migration);
      const { changedNodes, deleted } = getDataEffect(migrations);
      if (deleted.object + deleted.value + deleted.peer > 0) return "WOULD_DELETE_DATA";
      if (changedNodes > 0) return "WOULD_CHANGE_DATA";
      // A migration whose objects the check did not count may still change or delete data.
      return migrations.some(({ kind_counts }) => kind_counts === null)
        ? "DATA_NOT_COUNTED"
        : "NO_DATA_CHANGE";
    }
  }
}

export interface MergeOutcomeOperation {
  step: BeforeMergeStep;
  position: number;
}

export interface MergeOutcomeCount {
  outcome: MergeOutcome;
  operationCount: number;
  firstOperation: MergeOutcomeOperation | null;
  /** The migrations that these operations would start, each counted once. */
  migrationCount: number;
  /** The validations of these operations that failed or could not run, each counted once. */
  failedValidationCount: number;
  /** The schema changes that hold these operations. */
  stepCount: number;
}

interface OutcomeBucket {
  outcome: MergeOutcome;
  operationCount: number;
  firstOperation: MergeOutcomeOperation | null;
  migrationIds: Set<string>;
  validationIds: Set<string>;
  stepIds: Set<string>;
}

export interface SideOperations {
  total: number;
  counts: Partial<Record<MergeOutcome, number>>;
  uncountedStepCount: number;
}

export interface MergeOutcomes {
  bySide: Record<MergeStepSide, SideOperations>;
  /** One count per outcome, in the order of the outcomes, with zero for an outcome no operation has. */
  counts: MergeOutcomeCount[];
  /** Every operation that the counts hold. */
  total: number;
  /** Whether the result holds schema changes on a page the view did not read, whose operations are not counted. */
  isPartial: boolean;
  /** The schema changes whose number of operations is not known, so their operations are not counted. */
  uncountedStepCount: number;
}

/** Each operation contributes once to the merge and once to its direction. */
export function countMergeOutcomes(
  result: BeforeMergeResult,
  getOperationCount: (step: BeforeMergeStep) => number | undefined
): MergeOutcomes {
  const buckets = new Map(
    MERGE_OUTCOMES.map((outcome): [MergeOutcome, OutcomeBucket] => [
      outcome,
      {
        outcome,
        operationCount: 0,
        firstOperation: null,
        migrationIds: new Set(),
        validationIds: new Set(),
        stepIds: new Set(),
      },
    ])
  );
  const bySide: MergeOutcomes["bySide"] = {
    MAIN: { total: 0, counts: {}, uncountedStepCount: 0 },
    BRANCH: { total: 0, counts: {}, uncountedStepCount: 0 },
  };
  for (const step of result.steps.items) {
    const side = bySide[getStepSide(step)];
    const count = getOperationCount(step);
    if (count === undefined) {
      side.uncountedStepCount += 1;
      continue;
    }
    const operationAt = indexStepOperations(step);
    for (let position = 0; position < count; position++) {
      const onMain = operationAt(position);
      const outcome = getOperationOutcome(onMain);
      const bucket = buckets.get(outcome);
      if (!bucket) throw new Error(`Unknown merge outcome: ${outcome}`);
      side.total++;
      side.counts[outcome] = (side.counts[outcome] ?? 0) + 1;
      bucket.operationCount++;
      bucket.firstOperation ??= { step, position };
      bucket.stepIds.add(step.id);
      for (const { migration } of onMain.migrations) {
        bucket.migrationIds.add(`${step.id}/${migration.id}`);
      }
      if (outcome !== "WOULD_FAIL") continue;
      for (const validation of onMain.failedValidations) {
        bucket.validationIds.add(`${step.id}/${validation.id}`);
      }
    }
  }

  const counts = Array.from(
    buckets.values(),
    (bucket): MergeOutcomeCount => ({
      outcome: bucket.outcome,
      operationCount: bucket.operationCount,
      firstOperation: bucket.firstOperation,
      migrationCount: bucket.migrationIds.size,
      failedValidationCount: bucket.validationIds.size,
      stepCount: bucket.stepIds.size,
    })
  );

  return {
    counts,
    bySide,
    total: bySide.MAIN.total + bySide.BRANCH.total,
    isPartial: result.steps.items.length < result.steps.count,
    uncountedStepCount: bySide.MAIN.uncountedStepCount + bySide.BRANCH.uncountedStepCount,
  };
}

export function isStepResultIncomplete(step: BeforeMergeStep): boolean {
  return (
    step.migrations.items.length < step.migrations.count ||
    step.validations.items.length < step.validations.count
  );
}

/** Group the stored operations by what the merge would do on the other side, apart from those it leaves out. */
export function groupMergeOperations(step: BeforeMergeStep, operations: SchemaChangeOperation[]) {
  const incomplete = isStepResultIncomplete(step);
  const operationAt = indexStepOperations(step);
  const rows = operations.flatMap((operation) => {
    const result = operationAt(operation.position);
    if (result.leftOut) return [];
    const outcome =
      incomplete && result.state === "PASSES" ? "DATA_NOT_COUNTED" : getOperationOutcome(result);
    return [{ operation, result, outcome }];
  });
  return MERGE_OUTCOMES.map((outcome) => ({
    outcome,
    rows: rows.filter((row) => row.outcome === outcome),
  })).filter((group) => group.rows.length > 0);
}
