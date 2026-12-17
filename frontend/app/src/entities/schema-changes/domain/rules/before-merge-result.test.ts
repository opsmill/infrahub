import { describe, expect, test } from "vitest";

import { mapToBeforeMergeResult } from "@/entities/schema-changes/api/before-merge-result.mappers";
import { mapToSchemaChangeSummary } from "@/entities/schema-changes/api/schema-change.mappers";
import type { BeforeMergeStep } from "@/entities/schema-changes/domain/model/before-merge-result";

import {
  generateBeforeMergeMigrationWire,
  generateBeforeMergeResultWire,
  generateBeforeMergeStepWire,
  generateWouldFailStepWire,
} from "../../../../../tests/fake/before-merge-result";
import {
  generateSchemaChangeOperation,
  generateSummaryWire,
} from "../../../../../tests/fake/schema-change";
import {
  findListedRevision,
  getMergeCheckState,
  getMergeStop,
  getOperationOnMain,
  getRevisionOnMain,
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
    expect(getMergeCheckState(null)).toBe("NOT_CHECKED");
  });

  test("reads a running and a failed check", () => {
    expect(getMergeCheckState(result({ status: "RUNNING" }, []))).toBe("CHECKING");
    expect(getMergeCheckState(result({ status: "FAILED", error: "Out of memory" }, []))).toBe(
      "CHECK_FAILED"
    );
  });

  test("says the merge would be refused when the merge as a whole or one step is refused", () => {
    expect(getMergeCheckState(result({ refusals: ["Renamed on main"] }))).toBe("REFUSED");
    expect(
      getMergeCheckState(result({}, [generateBeforeMergeStepWire({ status: "CONFLICT" })]))
    ).toBe("REFUSED");
  });

  test("says the merge would fail when a step would fail, and passes otherwise", () => {
    expect(getMergeCheckState(result({}, [generateWouldFailStepWire()]))).toBe("WOULD_FAIL");
    expect(getMergeCheckState(result())).toBe("PASSES");
  });
});

describe("getRevisionOnMain", () => {
  test("says an applied revision is not checked when no result is stored or the check failed", () => {
    expect(getRevisionOnMain(null, REVISION)?.state).toBe("NOT_CHECKED");
    expect(getRevisionOnMain(result({ status: "FAILED" }, []), REVISION)?.state).toBe(
      "NOT_CHECKED"
    );
  });

  test("shows nothing for a staged revision, which a merge does not apply", () => {
    expect(getRevisionOnMain(result(), { ...REVISION, status: "STAGED" })).toBeNull();
  });

  test("finds the step of the revision by its ID and counts the objects that would fail", () => {
    const onMain = getRevisionOnMain(result({}, [generateWouldFailStepWire()]), REVISION);

    expect(onMain?.state).toBe("WOULD_FAIL");
    expect(onMain?.failingNodes).toBe(37);
  });

  test("finds the step of the revision by its branch and version", () => {
    const step = generateBeforeMergeStepWire({
      status: "SKIPPED",
      schema_change: { id: "other-id", branch: "add-serial", version: 2 },
    });

    expect(getRevisionOnMain(result({}, [step]), REVISION)?.state).toBe("LEFT_OUT");
  });

  test("does not take the step of a revision of another branch with the same version", () => {
    const step = generateBeforeMergeStepWire({
      schema_change: { id: "other-id", branch: "main", version: 2 },
    });

    expect(getRevisionOnMain(result({}, [step]), REVISION)?.state).toBe("NOT_CHECKED");
  });

  test("reads a refused step and a step after a refused one", () => {
    expect(
      getRevisionOnMain(result({}, [generateBeforeMergeStepWire({ status: "CONFLICT" })]), REVISION)
        ?.state
    ).toBe("REFUSED");
    expect(
      getRevisionOnMain(
        result({}, [generateBeforeMergeStepWire({ status: "NOT_CHECKED" })]),
        REVISION
      )?.state
    ).toBe("NOT_CHECKED");
  });

  test("shows nothing when the step of the revision can be on a page that the view did not read", () => {
    const wire = generateBeforeMergeResultWire({}, [
      generateBeforeMergeStepWire({ schema_change: { id: "x", branch: "add-serial", version: 9 } }),
    ]);

    expect(
      getRevisionOnMain(
        mapToBeforeMergeResult({ ...wire, steps: { ...wire.steps, count: 60 } }),
        REVISION
      )
    ).toBeNull();
  });

  test("says the check is running", () => {
    expect(getRevisionOnMain(result({ status: "RUNNING" }, []), REVISION)?.state).toBe("CHECKING");
  });
});

describe("getOperationOnMain", () => {
  test("says an operation that caused a failed validation would fail, with its objects", () => {
    const step = onlyStep({}, [generateWouldFailStepWire()]);

    const onMain = getOperationOnMain(step, 0);

    expect(onMain.state).toBe("WOULD_FAIL");
    expect(onMain.failingNodes).toBe(37);
    expect(onMain.failedValidations).toHaveLength(1);
    expect(getOperationOnMain(step, 1).state).toBe("PASSES");
  });

  test("says an operation is left out on the default branch, with its reason", () => {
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

    const onMain = getOperationOnMain(step, 2);

    expect(onMain.state).toBe("LEFT_OUT");
    expect(onMain.leftOut?.reason).toBe("ALREADY_EXISTS_ON_DEFAULT_BRANCH");
  });

  test("lists the migrations that an operation would start on the default branch, with their cause", () => {
    const step = onlyStep({}, [
      generateBeforeMergeStepWire({
        migrations: {
          count: 2,
          edges: [
            { node: generateBeforeMergeMigrationWire() },
            {
              node: generateBeforeMergeMigrationWire({
                id: "before-merge-migration-2",
                causes: [{ cause: "DERIVED", position: 1 }],
              }),
            },
          ],
        },
      }),
    ]);

    expect(getOperationOnMain(step, 0).migrations).toEqual([
      expect.objectContaining({ cause: "STATED" }),
    ]);
    expect(getOperationOnMain(step, 1).migrations).toEqual([
      expect.objectContaining({ cause: "DERIVED" }),
    ]);
  });

  test("says an operation is not checked when the merge would be refused at or before its revision", () => {
    const step = onlyStep({}, [generateBeforeMergeStepWire({ status: "CONFLICT" })]);

    expect(getOperationOnMain(step, 0).state).toBe("NOT_CHECKED");
  });
});

describe("getMergeStop", () => {
  const step = (position: number, status: string, version: number) =>
    generateBeforeMergeStepWire({
      id: `step-${position}`,
      position,
      status: status as never,
      schema_change: { id: `change-${version}`, branch: "add-serial", version },
    });

  test("finds the first schema change that would fail, its place and what comes after it", () => {
    const stop = getMergeStop(
      result({}, [
        step(0, "PASSES", 27),
        {
          ...generateWouldFailStepWire(),
          id: "step-1",
          position: 1,
          schema_change: { id: "change-28", branch: "add-serial", version: 28 },
        },
        step(2, "PASSES", 29),
        step(3, "WOULD_FAIL", 30),
      ])
    );

    expect(stop?.step.id).toBe("step-1");
    expect(stop?.place).toBe(2);
    expect(stop?.total).toBe(4);
    expect(stop?.failingNodes).toBe(37);
    expect(stop?.failingAfter).toBe(1);
    expect(stop?.notCheckedAfter).toBe(0);
  });

  test("counts the schema changes after a refused one that the check did not check", () => {
    const stop = getMergeStop(
      result({}, [
        step(0, "PASSES", 1),
        step(1, "CONFLICT", 2),
        step(2, "NOT_CHECKED", 3),
        step(3, "NOT_CHECKED", 4),
      ])
    );

    expect(stop?.place).toBe(2);
    expect(stop?.notCheckedAfter).toBe(2);
  });

  test("does not give a total when the view did not read every step", () => {
    const wire = generateBeforeMergeResultWire({}, [step(0, "WOULD_FAIL", 1)]);
    const stop = getMergeStop(
      mapToBeforeMergeResult({ ...wire, steps: { ...wire.steps, count: 80 } })
    );

    expect(stop?.place).toBe(1);
    expect(stop?.total).toBeNull();
  });

  test("finds no stop for a passing, running or missing check, or a schema change of main", () => {
    expect(getMergeStop(null)).toBeNull();
    expect(getMergeStop(result({}, [step(0, "PASSES", 1)]))).toBeNull();
    expect(getMergeStop(result({ status: "RUNNING" }, [step(0, "WOULD_FAIL", 1)]))).toBeNull();
    expect(
      getMergeStop(result({}, [{ ...step(0, "WOULD_FAIL", 1), direction: "DEFAULT_ON_BRANCH" }]))
    ).toBeNull();
  });
});

describe("findListedRevision", () => {
  const LISTED = [
    mapToSchemaChangeSummary(generateSummaryWire({ id: "change-2", version: 2 })),
    mapToSchemaChangeSummary(generateSummaryWire({ id: "change-1", version: 1 })),
  ];

  test.each([
    ["by its ID", { id: "change-1", branch: "add-serial", version: 9 }, "change-1"],
    [
      "by its version on the branch",
      { id: "other-id", branch: "add-serial", version: 2 },
      "change-2",
    ],
    [
      "not by the version of another branch",
      { id: "other-id", branch: "main", version: 2 },
      undefined,
    ],
  ])("finds the schema change of a step %s", (_, schemaChange, expectedId) => {
    // GIVEN
    const step = onlyStep({}, [generateBeforeMergeStepWire({ schema_change: schemaChange })]);

    // WHEN
    const listed = findListedRevision(step, LISTED, "add-serial");

    // THEN
    expect(listed?.id).toBe(expectedId);
  });
});
