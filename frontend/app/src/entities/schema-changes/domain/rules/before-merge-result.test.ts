import { describe, expect, test } from "vitest";

import { mapToBeforeMergeResult } from "@/entities/schema-changes/api/before-merge-result.mappers";
import type { BeforeMergeStep } from "@/entities/schema-changes/domain/model/before-merge-result";

import {
  generateBeforeMergeMigrationWire,
  generateBeforeMergeResultWire,
  generateBeforeMergeStepWire,
  generateWouldFailStepWire,
} from "../../../../../tests/fake/before-merge-result";
import { generateSchemaChangeOperation } from "../../../../../tests/fake/schema-change";
import { getMergeCheckState, getOperationOnMain, getRevisionOnMain } from "./before-merge-result";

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
