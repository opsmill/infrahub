import { describe, expect, test } from "vitest";

import { mapToBeforeMergeResult } from "@/entities/schema-changes/api/before-merge-result.mappers";
import type { MergeOutcomeCount } from "@/entities/schema-changes/domain/rules/before-merge-outcomes";
import { getMergeStop } from "@/entities/schema-changes/domain/rules/before-merge-result";

import {
  generateBeforeMergeResultWire,
  generateBeforeMergeStepWire,
} from "../../../../tests/fake/before-merge-result";
import {
  getMergeStopPlace,
  getMergeStopVersion,
  getNotCheckedAfterText,
  getSectionDetail,
  getSectionName,
} from "./result-on-main.view";

type StepWire = ReturnType<typeof generateBeforeMergeStepWire>;

const step = (position: number, status: StepWire["status"], version: number | null) =>
  generateBeforeMergeStepWire({
    id: `step-${position}`,
    position,
    status,
    schema_change: { id: `change-${position}`, branch: "add-serial", version },
  });

function stopOf(steps: StepWire[], count = steps.length) {
  const wire = generateBeforeMergeResultWire({}, steps);
  const stop = getMergeStop(mapToBeforeMergeResult({ ...wire, steps: { ...wire.steps, count } }));
  if (!stop) throw new Error("The result has no stop");
  return stop;
}

describe("the words for where the merge would stop", () => {
  test("give the version and place of the schema change, and the ones after it that are not checked", () => {
    const stop = stopOf([
      step(0, "PASSES", 27),
      step(1, "CONFLICT", 29),
      step(2, "NOT_CHECKED", 30),
    ]);

    expect(getMergeStopVersion(stop)).toBe("00029");
    expect(getMergeStopPlace(stop, stop.total)).toBe("2 of 3");
    expect(getNotCheckedAfterText(stop)).toBe("1 schema change after it isn't checked");
  });

  test("count several schema changes that are not checked", () => {
    const stop = stopOf([
      step(0, "CONFLICT", 1),
      step(1, "NOT_CHECKED", 2),
      step(2, "NOT_CHECKED", 3),
    ]);

    expect(getNotCheckedAfterText(stop)).toBe("2 schema changes after it aren't checked");
  });

  test("say nothing about the schema changes after it when the check checked them", () => {
    expect(
      getNotCheckedAfterText(stopOf([step(0, "WOULD_FAIL", 1), step(1, "PASSES", 2)]))
    ).toBeNull();
  });

  test("leave out the total when not every step is read, and the version when the step has none", () => {
    const stop = stopOf([step(0, "WOULD_FAIL", null)], 80);

    expect(getMergeStopPlace(stop, stop.total)).toBe("schema change 1");
    expect(getMergeStopPlace(stop, 80)).toBe("1 of 80");
    expect(getMergeStopVersion(stop)).toBeNull();
  });
});

describe("the words of a section of the bar of outcomes", () => {
  const [step] = mapToBeforeMergeResult(
    generateBeforeMergeResultWire({}, [generateBeforeMergeStepWire()])
  ).steps.items;
  if (!step) throw new Error("The result has no step");
  const COUNT: MergeOutcomeCount = {
    outcome: "WOULD_FAIL",
    operations: [
      { step, position: 0 },
      { step, position: 1 },
    ],
    migrationCount: 1,
    failingNodes: 3,
    stepCount: 2,
  };

  test("name its operations and their outcome on the default branch", () => {
    // WHEN
    const name = getSectionName(COUNT, "trunk");

    // THEN
    expect(name).toBe("2 operations would fail on trunk");
  });

  test("give the failing objects, the migrations and the schema changes, without the ones it has none of", () => {
    // GIVEN
    const count = { ...COUNT, migrationCount: 0 };

    // WHEN
    const detail = getSectionDetail(count);

    // THEN
    expect(detail).toBe("3 objects · 2 schema changes");
  });
});
