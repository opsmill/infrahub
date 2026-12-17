import { describe, expect, test } from "vitest";

import { mapToBeforeMergeResult } from "@/entities/schema-changes/api/before-merge-result.mappers";

import {
  generateBeforeMergeMigrationWire,
  generateBeforeMergeResultWire,
  generateBeforeMergeStepWire,
  generateWouldFailStepWire,
} from "../../../../../tests/fake/before-merge-result";
import { generateSchemaChangeOperation } from "../../../../../tests/fake/schema-change";
import { countMergeOutcomes, countStepOperations } from "./before-merge-outcomes";

function result(...args: Parameters<typeof generateBeforeMergeResultWire>) {
  return mapToBeforeMergeResult(generateBeforeMergeResultWire(...args));
}

function countsOf(outcomes: ReturnType<typeof countMergeOutcomes>) {
  return Object.fromEntries(
    outcomes.counts.map(({ outcome, operations }) => [outcome, operations.length])
  );
}

const deletingMigration = generateBeforeMergeMigrationWire({
  id: "before-merge-migration-delete",
  migration_name: "node.remove",
  kind_counts: [{ kind: "InfraCircuitLegacy", node_count: 45, deleted_count: 45 }],
  causes: [{ cause: "STATED", position: 0 }],
});

// The example result of the static before-merge data: a failure, a pass, a deletion and a skipped step.
const MAIN_RESULT = result({}, [
  generateWouldFailStepWire({ id: "step-1", position: 0 }),
  generateBeforeMergeStepWire({
    id: "step-2",
    position: 1,
    schema_change: { id: "change-4", branch: "add-serial", version: 4 },
    left_out_operations: [
      {
        reason: "ALREADY_EXISTS_ON_DEFAULT_BRANCH",
        operation: generateSchemaChangeOperation({ position: 2 }),
      },
    ],
    migrations: {
      count: 2,
      edges: [
        { node: generateBeforeMergeMigrationWire() },
        {
          node: generateBeforeMergeMigrationWire({
            id: "before-merge-migration-2",
            kind_counts: null,
            causes: [{ cause: "DERIVED", position: 1 }],
          }),
        },
      ],
    },
  }),
  generateBeforeMergeStepWire({
    id: "step-3",
    position: 2,
    schema_change: { id: "change-5", branch: "add-serial", version: 5 },
    migrations: { count: 1, edges: [{ node: deletingMigration }] },
  }),
  generateBeforeMergeStepWire({
    id: "step-4",
    position: 3,
    status: "SKIPPED",
    schema_change: { id: "change-6", branch: "add-serial", version: 6 },
    left_out_operations: [0, 1].map((position) => ({
      reason: "ALREADY_EXISTS_ON_DEFAULT_BRANCH" as const,
      operation: generateSchemaChangeOperation({ position }),
    })),
  }),
]);

describe("countStepOperations", () => {
  test("takes the operation count of the schema change when it is known", () => {
    // GIVEN
    const [step] = MAIN_RESULT.steps.items;
    if (!step) throw new Error("The result has no step");

    // WHEN
    const count = countStepOperations(step, 4);

    // THEN
    expect(count).toBe(4);
  });

  test("counts at least every position that the step names when the count is not known or lower", () => {
    // GIVEN
    const step = MAIN_RESULT.steps.items[1];
    if (!step) throw new Error("The result has no second step");

    // WHEN
    const counts = [countStepOperations(step, undefined), countStepOperations(step, 1)];

    // THEN
    expect(counts).toEqual([3, 3]);
  });
});

describe("countMergeOutcomes", () => {
  test("sorts every operation of every step by its outcome, and the counts add up to the total", () => {
    // GIVEN
    const unknownOperationCount = () => undefined;

    // WHEN
    const outcomes = countMergeOutcomes(MAIN_RESULT, unknownOperationCount);

    // THEN
    expect(countsOf(outcomes)).toEqual({
      WOULD_FAIL: 1,
      WOULD_DELETE_DATA: 1,
      WOULD_CHANGE_DATA: 1,
      DATA_NOT_COUNTED: 1,
      NO_DATA_CHANGE: 0,
      NOT_CHECKED: 3,
    });
    expect(outcomes.total).toBe(7);
    expect(outcomes.isPartial).toBe(false);
  });

  test("counts an operation that the result does not name as one that changes no data", () => {
    // GIVEN
    const operationCount = (step: { id: string }) => (step.id === "step-1" ? 3 : undefined);

    // WHEN
    const outcomes = countMergeOutcomes(MAIN_RESULT, operationCount);

    // THEN
    expect(countsOf(outcomes)).toMatchObject({ WOULD_FAIL: 1, NO_DATA_CHANGE: 2 });
    expect(outcomes.total).toBe(9);
  });

  test("counts the objects that would fail and the migrations of an outcome once each", () => {
    // GIVEN
    const unknownOperationCount = () => undefined;

    // WHEN
    const outcomes = countMergeOutcomes(MAIN_RESULT, unknownOperationCount);

    // THEN
    const byOutcome = Object.fromEntries(outcomes.counts.map((count) => [count.outcome, count]));
    expect(byOutcome.WOULD_FAIL?.failingNodes).toBe(37);
    expect(byOutcome.WOULD_DELETE_DATA?.migrationCount).toBe(1);
    expect(byOutcome.DATA_NOT_COUNTED?.migrationCount).toBe(1);
    expect(byOutcome.NOT_CHECKED?.stepCount).toBe(2);
  });

  test("lists the operations of an outcome in the order the merge applies them", () => {
    // GIVEN
    const unknownOperationCount = () => undefined;

    // WHEN
    const outcomes = countMergeOutcomes(MAIN_RESULT, unknownOperationCount);

    // THEN
    const notChecked = outcomes.counts.find(({ outcome }) => outcome === "NOT_CHECKED");
    expect(notChecked?.operations.map(({ step, position }) => [step.id, position])).toEqual([
      ["step-2", 2],
      ["step-4", 0],
      ["step-4", 1],
    ]);
  });

  test("counts every operation of a refused step and of the steps after it as not checked", () => {
    // GIVEN
    const refused = result({}, [
      generateBeforeMergeStepWire({ id: "step-1", status: "CONFLICT" }),
      generateWouldFailStepWire({ id: "step-2", status: "NOT_CHECKED" }),
    ]);

    // WHEN
    const outcomes = countMergeOutcomes(refused, () => 2);

    // THEN
    expect(countsOf(outcomes)).toMatchObject({ WOULD_FAIL: 0, NOT_CHECKED: 4 });
  });

  test("counts the operations of a passing migration whose objects were not counted apart from those that change no data", () => {
    // GIVEN
    const notCounted = result({}, [
      generateBeforeMergeStepWire({
        migrations: {
          count: 1,
          edges: [{ node: generateBeforeMergeMigrationWire({ kind_counts: null }) }],
        },
      }),
    ]);

    // WHEN
    const outcomes = countMergeOutcomes(notCounted, () => 1);

    // THEN
    expect(countsOf(outcomes)).toMatchObject({ DATA_NOT_COUNTED: 1, NO_DATA_CHANGE: 0 });
  });

  test("leaves out the steps that run a schema change of the default branch on the branch", () => {
    // GIVEN
    const withDefaultBranchStep = result({}, [
      generateBeforeMergeStepWire({ id: "step-1" }),
      generateBeforeMergeStepWire({
        id: "step-2",
        position: 1,
        direction: "DEFAULT_ON_BRANCH",
        schema_change: { id: "change-main", branch: "main", version: 9 },
      }),
    ]);

    // WHEN
    const outcomes = countMergeOutcomes(withDefaultBranchStep, () => 2);

    // THEN
    expect(outcomes.total).toBe(2);
    expect(
      outcomes.counts.flatMap(({ operations }) => operations.map(({ step }) => step.id))
    ).not.toContain("step-2");
  });

  test("says when steps on a page the view did not read are left out of the counts", () => {
    // GIVEN
    const wire = generateBeforeMergeResultWire();
    const partial = mapToBeforeMergeResult({ ...wire, steps: { ...wire.steps, count: 60 } });

    // WHEN
    const outcomes = countMergeOutcomes(partial, () => 1);

    // THEN
    expect(outcomes.isPartial).toBe(true);
    expect(outcomes.total).toBe(1);
  });
});
