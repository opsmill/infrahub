import { SchemaChangeStepDirection } from "@/shared/api/graphql/generated/types";

import type {
  BeforeMergeResult,
  BeforeMergeStep,
} from "@/entities/schema-changes/domain/model/before-merge-result";
import type { SchemaChangeOperation } from "@/entities/schema-changes/domain/model/schema-change";
import {
  indexStepOperations,
  type OperationOnMain,
} from "@/entities/schema-changes/domain/rules/before-merge-result";
import { getDataEffect } from "@/entities/schema-changes/domain/rules/staged-schema-change";

/** The outcomes of the operations of a merge on the default branch, from the worst to the mildest. */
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
 * the merge does not run it on the default branch.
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

export interface MergeOutcomes {
  /** One count per outcome, in the order of the outcomes, with zero for an outcome no operation has. */
  counts: MergeOutcomeCount[];
  /** Every operation that the counts hold. */
  total: number;
  /** Whether the result holds schema changes on a page the view did not read, whose operations are not counted. */
  isPartial: boolean;
  /** The schema changes of the branch whose number of operations is not known, so their operations are not counted. */
  uncountedStepCount: number;
}

/**
 * The operations of every schema change of the branch that the merge would apply, by their outcome
 * on the default branch. The counts add up to the operations of the steps of the branch that the
 * view read and whose number of operations is known; a step that runs a schema change of the
 * default branch on the branch is not counted.
 */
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
  let uncountedStepCount = 0;

  const branchSteps = result.steps.items.filter(
    (step) => step.direction === SchemaChangeStepDirection.BRANCH_ON_DEFAULT
  );
  for (const step of branchSteps) {
    const count = getOperationCount(step);
    if (count === undefined) {
      uncountedStepCount += 1;
      continue;
    }
    const operationAt = indexStepOperations(step);
    for (let position = 0; position < count; position++) {
      const onMain = operationAt(position);
      const outcome = getOperationOutcome(onMain);
      const bucket = buckets.get(outcome);
      if (!bucket) throw new Error(`Unknown merge outcome: ${outcome}`);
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
    total: counts.reduce((sum, group) => sum + group.operationCount, 0),
    isPartial: result.steps.items.length < result.steps.count,
    uncountedStepCount,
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
