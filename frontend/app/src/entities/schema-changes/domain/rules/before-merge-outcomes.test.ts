import { describe, expect, test } from "vitest";

import { mapToBeforeMergeResult } from "@/entities/schema-changes/api/before-merge-result.mappers";

import {
  generateBeforeMergeMigrationWire,
  generateBeforeMergeResultWire,
  generateBeforeMergeStepWire,
  generateMainOnBranchStepWire,
  generateWouldFailStepWire,
} from "../../../../../tests/fake/before-merge-result";
import { generateSchemaChangeOperation } from "../../../../../tests/fake/schema-change";
import { countMergeOutcomes, groupMergeOperations } from "./before-merge-outcomes";

function result(...args: Parameters<typeof generateBeforeMergeResultWire>) {
  return mapToBeforeMergeResult(generateBeforeMergeResultWire(...args));
}

function countsOf(outcomes: ReturnType<typeof countMergeOutcomes>) {
  return Object.fromEntries(
    outcomes.counts.map(({ outcome, operationCount }) => [outcome, operationCount])
  );
}

const deletingMigration = generateBeforeMergeMigrationWire({
  id: "before-merge-migration-delete",
  migration_name: "node.remove",
  kind_counts: [{ kind: "InfraCircuitLegacy", node_count: 45, deleted_count: 45 }],
  causes: [{ cause: "STATED", position: 0 }],
});

// A result with a failure, a pass, a deletion and a skipped step.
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

// The number of operations of the schema change of each step of the main result.
const MAIN_OPERATION_COUNTS: Record<string, number> = {
  "step-1": 1,
  "step-2": 3,
  "step-3": 1,
  "step-4": 2,
};
const mainOperationCount = (step: { id: string }) => MAIN_OPERATION_COUNTS[step.id];

describe("countMergeOutcomes", () => {
  test("sorts every operation of every step by its outcome, and the counts add up to the total", () => {
    // GIVEN
    const operationCount = mainOperationCount;

    // WHEN
    const outcomes = countMergeOutcomes(MAIN_RESULT, operationCount);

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
    expect(outcomes.uncountedStepCount).toBe(0);
  });

  test("counts an operation that the result does not name as one that changes no data", () => {
    // GIVEN
    const operationCount = (step: { id: string }) =>
      step.id === "step-1" ? 3 : mainOperationCount(step);

    // WHEN
    const outcomes = countMergeOutcomes(MAIN_RESULT, operationCount);

    // THEN
    expect(countsOf(outcomes)).toMatchObject({ WOULD_FAIL: 1, NO_DATA_CHANGE: 2 });
    expect(outcomes.total).toBe(9);
  });

  test("leaves out and counts apart the steps whose number of operations is not known", () => {
    // GIVEN
    const operationCount = (step: { id: string }) =>
      step.id === "step-4" ? undefined : mainOperationCount(step);

    // WHEN
    const outcomes = countMergeOutcomes(MAIN_RESULT, operationCount);

    // THEN
    expect(outcomes.total).toBe(5);
    expect(outcomes.uncountedStepCount).toBe(1);
  });

  test("counts the failed validations and the migrations of an outcome once each", () => {
    // GIVEN
    const operationCount = mainOperationCount;

    // WHEN
    const outcomes = countMergeOutcomes(MAIN_RESULT, operationCount);

    // THEN
    const byOutcome = Object.fromEntries(outcomes.counts.map((count) => [count.outcome, count]));
    expect(byOutcome.WOULD_FAIL?.failedValidationCount).toBe(1);
    expect(byOutcome.WOULD_DELETE_DATA?.migrationCount).toBe(1);
    expect(byOutcome.DATA_NOT_COUNTED?.migrationCount).toBe(1);
    expect(byOutcome.NOT_CHECKED?.stepCount).toBe(2);
  });

  test("targets the first operation of an outcome in merge order", () => {
    // GIVEN
    const operationCount = mainOperationCount;

    // WHEN
    const outcomes = countMergeOutcomes(MAIN_RESULT, operationCount);

    // THEN
    const notChecked = outcomes.counts.find(({ outcome }) => outcome === "NOT_CHECKED");
    expect(notChecked?.operationCount).toBe(3);
    expect(notChecked?.firstOperation).toMatchObject({ step: { id: "step-2" }, position: 2 });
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

  test("counts both directions and reconciles each side with the overall bar", () => {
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
    expect(outcomes.total).toBe(4);
    expect(outcomes.bySide.MAIN.total).toBe(2);
    expect(outcomes.bySide.BRANCH.total).toBe(2);
    for (const { outcome, operationCount } of outcomes.counts) {
      expect(
        (outcomes.bySide.MAIN.counts[outcome] ?? 0) + (outcomes.bySide.BRANCH.counts[outcome] ?? 0)
      ).toBe(operationCount);
    }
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

describe("groupMergeOperations", () => {
  test("matches migrations by stored position and excludes operations left out of the merge", () => {
    // GIVEN
    const operations = [0, 1, 2, 3].map((position) => generateSchemaChangeOperation({ position }));
    const step = result({}, [
      generateMainOnBranchStepWire({
        left_out_operations: [
          {
            reason: "ALREADY_EXISTS_ON_DEFAULT_BRANCH",
            operation: generateSchemaChangeOperation({ position: 1 }),
          },
        ],
        migrations: {
          count: 2,
          edges: [
            {
              node: generateBeforeMergeMigrationWire({
                causes: [{ position: 3, cause: "DERIVED" }],
              }),
            },
            { node: deletingMigration },
          ],
        },
      }),
    ]).steps.items[0];
    if (!step) throw new Error("Missing merge step");

    // WHEN
    const groups = groupMergeOperations(step, operations);

    // THEN
    expect(
      groups.map(({ outcome, rows }) => [outcome, rows.map(({ operation }) => operation.position)])
    ).toEqual([
      ["WOULD_DELETE_DATA", [0]],
      ["WOULD_CHANGE_DATA", [3]],
      ["NO_DATA_CHANGE", [2]],
    ]);
    expect(groups[1]?.rows[0]?.result.migrations[0]?.cause).toBe("DERIVED");
  });

  test.each(["NOT_CHECKED", "CONFLICT"] as const)(
    "keeps %s operations out of the no change group",
    (status) => {
      // GIVEN
      const step = result({}, [
        generateMainOnBranchStepWire({ status, migrations: { count: 0, edges: [] } }),
      ]).steps.items[0];
      if (!step) throw new Error("Missing merge step");

      // WHEN
      const groups = groupMergeOperations(step, [generateSchemaChangeOperation()]);

      // THEN
      expect(groups.map(({ outcome }) => outcome)).toEqual(["NOT_CHECKED"]);
    }
  );

  test("does not claim no data change from a partial list of migrations", () => {
    // GIVEN
    const step = result({}, [generateMainOnBranchStepWire({ migrations: { count: 1, edges: [] } })])
      .steps.items[0];
    if (!step) throw new Error("Missing merge step");

    // WHEN
    const groups = groupMergeOperations(step, [generateSchemaChangeOperation()]);

    // THEN
    expect(groups.map(({ outcome }) => outcome)).toEqual(["DATA_NOT_COUNTED"]);
  });
});
