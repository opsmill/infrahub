import { describe, expect, test } from "vitest";

import { mapToBeforeMergeResult } from "@/entities/schema-changes/api/before-merge-result.mappers";
import type { MergeOutcomeCount } from "@/entities/schema-changes/domain/rules/before-merge-outcomes";
import { getMergeStops } from "@/entities/schema-changes/domain/rules/before-merge-result";

import {
  generateBeforeMergeResultWire,
  generateBeforeMergeStepWire,
} from "../../../../tests/fake/before-merge-result";
import {
  getDataEffectText,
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
  const [stop] = getMergeStops(
    mapToBeforeMergeResult({ ...wire, steps: { ...wire.steps, count } })
  );
  if (!stop) throw new Error("The result has no stop");
  return stop;
}

describe("the words for where the merge would stop", () => {
  test("give the version and place of the schema change, and the ones after it that are not checked", () => {
    // GIVEN
    const stop = stopOf([
      step(0, "PASSES", 27),
      step(1, "CONFLICT", 29),
      step(2, "NOT_CHECKED", 30),
    ]);

    // WHEN
    const words = [
      getMergeStopVersion(stop),
      getMergeStopPlace(stop, stop.total),
      getNotCheckedAfterText(stop),
    ];

    // THEN
    expect(words).toEqual(["00029", "2 of 3", "1 schema change after it isn't checked"]);
  });

  test("count several schema changes that are not checked", () => {
    // GIVEN
    const stop = stopOf([
      step(0, "CONFLICT", 1),
      step(1, "NOT_CHECKED", 2),
      step(2, "NOT_CHECKED", 3),
    ]);

    // WHEN
    const text = getNotCheckedAfterText(stop);

    // THEN
    expect(text).toBe("2 schema changes after it aren't checked");
  });

  test("say nothing about the schema changes after it when the check checked them", () => {
    // GIVEN
    const stop = stopOf([step(0, "WOULD_FAIL", 1), step(1, "PASSES", 2)]);

    // WHEN
    const text = getNotCheckedAfterText(stop);

    // THEN
    expect(text).toBeNull();
  });

  test("leave out the total when not every step is read, and the version when the step has none", () => {
    // GIVEN
    const stop = stopOf([step(0, "WOULD_FAIL", null)], 80);

    // WHEN
    const words = [
      getMergeStopPlace(stop, stop.total),
      getMergeStopPlace(stop, 80),
      getMergeStopVersion(stop),
    ];

    // THEN
    expect(words).toEqual(["schema change 1", "1 of 80", null]);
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
    failedValidationCount: 3,
    stepCount: 2,
  };

  test("name its operations and their outcome on the default branch", () => {
    // GIVEN
    const defaultBranch = "trunk";

    // WHEN
    const name = getSectionName(COUNT, defaultBranch);

    // THEN
    expect(name).toBe("2 operations would fail on trunk");
  });

  test("give the failed validations, the migrations and the schema changes, without the ones it has none of", () => {
    // GIVEN
    const count = { ...COUNT, migrationCount: 0 };

    // WHEN
    const detail = getSectionDetail(count);

    // THEN
    expect(detail).toBe("3 failed validations · 2 schema changes");
  });
});

describe("getDataEffectText", () => {
  const counted = { kind_counts: [{ kind: "InfraDevice", node_count: 3, deleted_count: 0 }] };

  test("says what the migrations would change and delete, unit by unit", () => {
    // GIVEN
    const effect = {
      isLowerBound: false,
      changedNodes: 120,
      deleted: { object: 2, value: 0, peer: 5 },
    };

    // WHEN
    const text = getDataEffectText(effect, [counted]);

    // THEN
    expect(text).toBe("would change 120 objects · would delete 2 objects · would delete 5 peers");
  });

  test("says how many migrations are not counted", () => {
    // GIVEN
    const effect = {
      isLowerBound: false,
      changedNodes: 0,
      deleted: { object: 0, value: 1, peer: 0 },
    };

    // WHEN
    const text = getDataEffectText(effect, [counted, { kind_counts: null }, { kind_counts: null }]);

    // THEN
    expect(text).toBe("would delete at least 1 value · 2 migrations not counted");
  });

  test("says nothing when the migrations would change nothing and every one is counted", () => {
    // GIVEN
    const effect = {
      isLowerBound: false,
      changedNodes: 0,
      deleted: { object: 0, value: 0, peer: 0 },
    };

    // WHEN
    const text = getDataEffectText(effect, [counted]);

    // THEN
    expect(text).toBeNull();
  });
});
