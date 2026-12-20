import { describe, expect, test } from "vitest";

import { mapToBeforeMergeResult } from "@/entities/schema-changes/api/before-merge-result.mappers";
import { mapToSchemaChangeSummary } from "@/entities/schema-changes/api/schema-change.mappers";
import type { BeforeMergeStep } from "@/entities/schema-changes/domain/model/before-merge-result";

import {
  generateBeforeMergeMigrationWire,
  generateBeforeMergeResultWire,
  generateBeforeMergeStepWire,
  generateBeforeMergeValidationWire,
  generateMainOnBranchStepWire,
  generateWouldFailStepWire,
} from "../../../../../tests/fake/before-merge-result";
import {
  generateSchemaChangeOperation,
  generateSummaryWire,
} from "../../../../../tests/fake/schema-change";
import {
  countResultFailedValidations,
  countSideStepsByStatus,
  findListedRevision,
  findMainChangeStep,
  getFailedDataValidations,
  getMainChangesOnBranch,
  getMergeCheckState,
  getMergeStops,
  getRevisionOnMain,
  indexStepOperations,
} from "./before-merge-result";

const REVISION = { id: "change-2", branch: "add-serial", version: 2, status: "APPLIED" } as const;

function result(...args: Parameters<typeof generateBeforeMergeResultWire>) {
  return mapToBeforeMergeResult(generateBeforeMergeResultWire(...args));
}

function onlyStep(...args: Parameters<typeof generateBeforeMergeResultWire>): BeforeMergeStep {
  const [step] = result(...args).steps.items;
  if (!step) throw new Error("The result has no step");
  return step;
}

describe("getMergeCheckState", () => {
  test("says the merge is not checked when no result is stored", () => {
    // GIVEN
    const noResult = null;

    // WHEN
    const state = getMergeCheckState(noResult);

    // THEN
    expect(state).toBe("NOT_CHECKED");
  });

  test("reads a running and a failed check", () => {
    // GIVEN
    const running = result({ status: "RUNNING" }, []);
    const failed = result({ status: "FAILED", error: "Out of memory" }, []);

    // WHEN
    const states = [getMergeCheckState(running), getMergeCheckState(failed)];

    // THEN
    expect(states).toEqual(["CHECKING", "CHECK_FAILED"]);
  });

  test("says the merge would be refused when the merge as a whole or one step is refused", () => {
    // GIVEN
    const refusedMerge = result({ refusals: ["Renamed on main"] });
    const refusedStep = result({}, [generateBeforeMergeStepWire({ status: "CONFLICT" })]);

    // WHEN
    const states = [getMergeCheckState(refusedMerge), getMergeCheckState(refusedStep)];

    // THEN
    expect(states).toEqual(["REFUSED", "REFUSED"]);
  });

  test("says the merge would fail when a step would fail, and passes otherwise", () => {
    // GIVEN
    const failing = result({}, [generateWouldFailStepWire()]);
    const passing = result();

    // WHEN
    const states = [getMergeCheckState(failing), getMergeCheckState(passing)];

    // THEN
    expect(states).toEqual(["WOULD_FAIL", "PASSES"]);
  });

  test("says the merge would fail when a data validation did not pass", () => {
    // GIVEN
    const failingData = resultWithFailedDataValidation();

    // WHEN
    const state = getMergeCheckState(failingData);

    // THEN
    expect(state).toBe("WOULD_FAIL");
  });
});

function resultWithFailedDataValidation() {
  return result({
    data_validations: {
      count: 2,
      edges: [
        { node: generateBeforeMergeValidationWire({ id: "data-1" }) },
        {
          node: generateBeforeMergeValidationWire({
            id: "data-2",
            position: 1,
            constraint_name: "node.uniqueness_constraints.update",
            result: "FAILED",
            causes: [],
            failing_nodes: { count: 2, hidden_count: 0, total: 2, edges: [] },
          }),
        },
      ],
    },
  });
}

describe("getFailedDataValidations", () => {
  test("keeps the data validations that did not pass", () => {
    // GIVEN
    const failingData = resultWithFailedDataValidation();

    // WHEN
    const failed = getFailedDataValidations(failingData);

    // THEN
    expect(failed.map(({ id }) => id)).toEqual(["data-2"]);
  });
});

describe("countResultFailedValidations", () => {
  test("counts the failed validations of the steps and of the data changes, not their objects", () => {
    // GIVEN
    const failing = result(
      {
        data_validations: {
          count: 1,
          edges: [
            {
              node: generateBeforeMergeValidationWire({
                id: "data-1",
                result: "FAILED",
                causes: [],
                failing_nodes: { count: 3, hidden_count: 0, total: 3, edges: [] },
              }),
            },
          ],
        },
      },
      [generateWouldFailStepWire()]
    );

    // WHEN
    const count = countResultFailedValidations(failing);

    // THEN
    expect(count).toBe(2);
  });
});

describe("getRevisionOnMain", () => {
  test("says an applied revision is not checked when no result is stored or the check failed", () => {
    // GIVEN
    const failed = result({ status: "FAILED" }, []);

    // WHEN
    const states = [
      getRevisionOnMain(null, REVISION)?.state,
      getRevisionOnMain(failed, REVISION)?.state,
    ];

    // THEN
    expect(states).toEqual(["NOT_CHECKED", "NOT_CHECKED"]);
  });

  test("shows nothing for a staged revision, which a merge does not apply", () => {
    // GIVEN
    const staged = { ...REVISION, status: "STAGED" as const };

    // WHEN
    const onMain = getRevisionOnMain(result(), staged);

    // THEN
    expect(onMain).toBeNull();
  });

  test("finds the step of the revision by its ID and counts its failed validations", () => {
    // GIVEN
    const failing = result({}, [generateWouldFailStepWire()]);

    // WHEN
    const onMain = getRevisionOnMain(failing, REVISION);

    // THEN
    expect(onMain?.state).toBe("WOULD_FAIL");
    expect(onMain?.failedValidations).toBe(1);
  });

  test("finds the step of the revision by its ID only", () => {
    // GIVEN
    const step = generateBeforeMergeStepWire({
      schema_change: { id: "other-id", branch: "add-serial", version: 2 },
    });

    // WHEN
    const onMain = getRevisionOnMain(result({}, [step]), REVISION);

    // THEN
    expect(onMain?.state).toBe("NOT_CHECKED");
  });

  test("reads a refused step and a step after a refused one", () => {
    // GIVEN
    const refused = result({}, [generateBeforeMergeStepWire({ status: "CONFLICT" })]);
    const notChecked = result({}, [generateBeforeMergeStepWire({ status: "NOT_CHECKED" })]);

    // WHEN
    const states = [
      getRevisionOnMain(refused, REVISION)?.state,
      getRevisionOnMain(notChecked, REVISION)?.state,
    ];

    // THEN
    expect(states).toEqual(["REFUSED", "NOT_CHECKED"]);
  });

  test("shows nothing when the step of the revision can be on a page that the view did not read", () => {
    // GIVEN
    const wire = generateBeforeMergeResultWire({}, [
      generateBeforeMergeStepWire({ schema_change: { id: "x", branch: "add-serial", version: 9 } }),
    ]);
    const partial = mapToBeforeMergeResult({ ...wire, steps: { ...wire.steps, count: 60 } });

    // WHEN
    const onMain = getRevisionOnMain(partial, REVISION);

    // THEN
    expect(onMain).toBeNull();
  });

  test("says the check is running", () => {
    // GIVEN
    const running = result({ status: "RUNNING" }, []);

    // WHEN
    const onMain = getRevisionOnMain(running, REVISION);

    // THEN
    expect(onMain?.state).toBe("CHECKING");
  });
});

describe("indexStepOperations", () => {
  test("says an operation that caused a failed validation would fail, with that validation", () => {
    // GIVEN
    const step = onlyStep({}, [generateWouldFailStepWire()]);

    // WHEN
    const operationAt = indexStepOperations(step);
    const [cause, other] = [operationAt(0), operationAt(1)];

    // THEN
    expect(cause.state).toBe("WOULD_FAIL");
    expect(cause.failedValidations).toHaveLength(1);
    expect(other.state).toBe("PASSES");
  });

  test("says an operation is left out on the default branch, with its reason", () => {
    // GIVEN
    const step = onlyStep({}, [
      generateBeforeMergeStepWire({
        left_out_operations: [
          {
            reason: "ALREADY_EXISTS_ON_DEFAULT_BRANCH",
            operation: generateSchemaChangeOperation({ position: 2 }),
          },
        ],
      }),
    ]);

    // WHEN
    const operationAt = indexStepOperations(step);
    const onMain = operationAt(2);

    // THEN
    expect(onMain.state).toBe("LEFT_OUT");
    expect(onMain.leftOut?.reason).toBe("ALREADY_EXISTS_ON_DEFAULT_BRANCH");
  });

  test("lists the migrations that an operation would start on the default branch, with their cause", () => {
    // GIVEN
    const step = onlyStep({}, [
      generateBeforeMergeStepWire({
        migrations: {
          count: 2,
          edges: [
            { node: generateBeforeMergeMigrationWire() },
            {
              node: generateBeforeMergeMigrationWire({
                id: "before-merge-migration-2",
                causes: [
                  { cause: "DERIVED", position: 1 },
                  { cause: "STATED", position: 1 },
                ],
              }),
            },
          ],
        },
      }),
    ]);

    // WHEN
    const operationAt = indexStepOperations(step);
    const migrations = [operationAt(0).migrations, operationAt(1).migrations];

    // THEN
    expect(migrations).toEqual([
      [expect.objectContaining({ cause: "STATED" })],
      [expect.objectContaining({ cause: "DERIVED" })],
    ]);
  });

  test("says an operation is not checked when the merge would be refused at or before its revision", () => {
    // GIVEN
    const step = onlyStep({}, [generateBeforeMergeStepWire({ status: "CONFLICT" })]);

    // WHEN
    const operationAt = indexStepOperations(step);
    const onMain = operationAt(0);

    // THEN
    expect(onMain.state).toBe("NOT_CHECKED");
  });
});

describe("getMergeStops", () => {
  const step = (position: number, status: string, version: number) =>
    generateBeforeMergeStepWire({
      id: `step-${position}`,
      position,
      status: status as never,
      schema_change: { id: `change-${version}`, branch: "add-serial", version },
    });

  test("finds the first schema change that would fail, its place and what comes after it", () => {
    // GIVEN
    const failing = result({}, [
      step(0, "PASSES", 27),
      {
        ...generateWouldFailStepWire(),
        id: "step-1",
        position: 1,
        schema_change: { id: "change-28", branch: "add-serial", version: 28 },
      },
      step(2, "PASSES", 29),
      step(3, "WOULD_FAIL", 30),
    ]);

    // WHEN
    const [stop] = getMergeStops(failing);

    // THEN
    expect(stop?.step.id).toBe("step-1");
    expect(stop?.place).toBe(2);
    expect(stop?.total).toBe(4);
    expect(stop?.notCheckedAfter).toBe(0);
  });

  test("counts the schema changes after a refused one that the check did not check", () => {
    // GIVEN
    const refused = result({}, [
      step(0, "PASSES", 1),
      step(1, "CONFLICT", 2),
      step(2, "NOT_CHECKED", 3),
      step(3, "NOT_CHECKED", 4),
    ]);

    // WHEN
    const [stop] = getMergeStops(refused);

    // THEN
    expect(stop?.place).toBe(2);
    expect(stop?.notCheckedAfter).toBe(2);
  });

  test("does not give a total when the view did not read every step", () => {
    // GIVEN
    const wire = generateBeforeMergeResultWire({}, [step(0, "WOULD_FAIL", 1)]);
    const partial = mapToBeforeMergeResult({ ...wire, steps: { ...wire.steps, count: 80 } });

    // WHEN
    const [stop] = getMergeStops(partial);

    // THEN
    expect(stop?.place).toBe(1);
    expect(stop?.total).toBeNull();
  });

  test("finds no stop for a passing, running or missing check", () => {
    // GIVEN
    const results = [
      null,
      result({}, [step(0, "PASSES", 1)]),
      result({ status: "RUNNING" }, [step(0, "WOULD_FAIL", 1)]),
    ];

    // WHEN
    const stops = results.map(getMergeStops);

    // THEN
    expect(stops).toEqual([[], [], []]);
  });

  test("finds a stop on each side, each counting only the schema changes of its side after it that are not checked", () => {
    // GIVEN
    const refusedOnBoth = result({}, [
      generateMainOnBranchStepWire({ id: "main-1", position: 0 }),
      generateMainOnBranchStepWire({ id: "main-2", position: 1, status: "CONFLICT" }),
      generateMainOnBranchStepWire({ id: "main-3", position: 2, status: "NOT_CHECKED" }),
      step(3, "PASSES", 1),
      step(4, "CONFLICT", 2),
      step(5, "NOT_CHECKED", 3),
      step(6, "NOT_CHECKED", 4),
    ]);

    // WHEN
    const stops = getMergeStops(refusedOnBoth);

    // THEN
    expect(
      stops.map(({ side, step: { id }, place, total, notCheckedAfter }) => ({
        side,
        id,
        place,
        total,
        notCheckedAfter,
      }))
    ).toEqual([
      { side: "MAIN", id: "main-2", place: 2, total: 3, notCheckedAfter: 1 },
      { side: "BRANCH", id: "step-4", place: 2, total: 4, notCheckedAfter: 2 },
    ]);
  });
});

describe("getMainChangesOnBranch", () => {
  test("lists the schema changes of main that the merge runs on the branch, in order, with their migrations", () => {
    // GIVEN
    const withMainSteps = result({}, [
      generateBeforeMergeStepWire({ id: "branch-1", position: 2 }),
      generateMainOnBranchStepWire({ id: "main-2", position: 1 }),
      generateMainOnBranchStepWire({ id: "main-1", position: 0 }),
    ]);

    // WHEN
    const onBranch = getMainChangesOnBranch(withMainSteps);

    // THEN
    expect(onBranch.steps.map(({ id }) => id)).toEqual(["main-1", "main-2"]);
    expect(onBranch.migrationCount).toBe(2);
    expect(onBranch.migrations).toHaveLength(2);
    expect(onBranch.isEveryMigrationRead).toBe(true);
  });

  test("counts the migrations of the checked schema changes only", () => {
    // GIVEN
    const refused = result({}, [
      generateMainOnBranchStepWire({ id: "main-1", position: 0 }),
      generateMainOnBranchStepWire({ id: "main-2", position: 1, status: "CONFLICT" }),
      generateMainOnBranchStepWire({ id: "main-3", position: 2, status: "NOT_CHECKED" }),
    ]);

    // WHEN
    const onBranch = getMainChangesOnBranch(refused);

    // THEN
    expect(onBranch.steps).toHaveLength(3);
    expect(onBranch.checkedCount).toBe(1);
    expect(onBranch.migrationCount).toBe(1);
    expect(onBranch.migrations).toHaveLength(1);
  });

  test("says when the result did not read every migration of a checked schema change", () => {
    // GIVEN
    const step = generateMainOnBranchStepWire();
    const partlyRead = result({}, [
      { ...step, migrations: { ...step.migrations, count: step.migrations.count + 1 } },
    ]);

    // WHEN
    const onBranch = getMainChangesOnBranch(partlyRead);

    // THEN
    expect(onBranch.isEveryMigrationRead).toBe(false);
  });
});

describe("findListedRevision", () => {
  const LISTED = [
    mapToSchemaChangeSummary(generateSummaryWire({ id: "change-2", version: 2 })),
    mapToSchemaChangeSummary(generateSummaryWire({ id: "change-1", version: 1 })),
  ];

  test.each([
    ["by its ID", { id: "change-1", branch: "add-serial", version: 9 }, "change-1"],
    ["not by its version", { id: "other-id", branch: "add-serial", version: 2 }, undefined],
  ])("finds the schema change of a step %s", (_, schemaChange, expectedId) => {
    // GIVEN
    const step = onlyStep({}, [generateBeforeMergeStepWire({ schema_change: schemaChange })]);

    // WHEN
    const listed = findListedRevision(step, LISTED);

    // THEN
    expect(listed?.id).toBe(expectedId);
  });
});

describe("countSideStepsByStatus", () => {
  test("counts the steps of each side by status, the passing ones first", () => {
    // GIVEN
    const refused = result({}, [
      generateMainOnBranchStepWire({ id: "main-1", position: 0, status: "NOT_CHECKED" }),
      generateMainOnBranchStepWire({ id: "main-2", position: 1, status: "CONFLICT" }),
      generateMainOnBranchStepWire({ id: "main-3", position: 2 }),
      generateBeforeMergeStepWire({ id: "branch-1", position: 3 }),
      generateBeforeMergeStepWire({ id: "branch-2", position: 4, status: "WOULD_FAIL" }),
    ]);

    // WHEN
    const main = countSideStepsByStatus(refused, "MAIN");
    const branch = countSideStepsByStatus(refused, "BRANCH");

    // THEN
    expect(main).toEqual({
      total: 3,
      counts: [
        { status: "PASSES", count: 1 },
        { status: "CONFLICT", count: 1 },
        { status: "NOT_CHECKED", count: 1 },
      ],
    });
    expect(branch).toEqual({
      total: 2,
      counts: [
        { status: "PASSES", count: 1 },
        { status: "WOULD_FAIL", count: 1 },
      ],
    });
  });
});

describe("findMainChangeStep", () => {
  test("finds the step of a schema change of main, and never a step of the branch", () => {
    // GIVEN
    const withBothSides = result({}, [
      generateMainOnBranchStepWire({ id: "main-step" }),
      generateBeforeMergeStepWire({ id: "branch-step", position: 1 }),
    ]);

    // WHEN
    const main = findMainChangeStep(withBothSides, "main-change-7");
    const branch = findMainChangeStep(withBothSides, "change-2");

    // THEN
    expect(main?.id).toBe("main-step");
    expect(branch).toBeUndefined();
  });
});
