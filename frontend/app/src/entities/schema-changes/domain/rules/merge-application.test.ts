import { describe, expect, test } from "vitest";

import { mapToMergeApplication } from "@/entities/schema-changes/api/merge-application.mappers";

import {
  generateMergeApplicationWire,
  generateMergeStepWire,
  REFUSED_BEFORE_FIRST_WRITE,
  ROLLED_BACK_IN_FINAL_CHECK,
  ROLLED_BACK_IN_MIGRATION,
} from "../../../../../tests/fake/merge-application";
import { generateSchemaChangeMigration } from "../../../../../tests/fake/schema-change";
import {
  countFinalCheckFailingObjects,
  countStepsByStatus,
  findRevisionMergeStep,
  getFailedStep,
  getMergeAttemptPlace,
  getNotAppliedMigrations,
  isCheckedAfterAttempt,
  isMergeAttemptShown,
} from "./merge-application";

const map = mapToMergeApplication;

describe("isMergeAttemptShown", () => {
  test("shows a merge that ended without changing the default branch", () => {
    // GIVEN
    const applications = [
      map(REFUSED_BEFORE_FIRST_WRITE),
      map(ROLLED_BACK_IN_MIGRATION),
      map(generateMergeApplicationWire({ status: "FAILED" })),
    ];

    // WHEN
    const shown = applications.map(isMergeAttemptShown);

    // THEN
    expect(shown).toEqual([true, true, true]);
  });

  test("shows nothing when no merge is stored, or the merge runs or applied", () => {
    // GIVEN
    const applications = [
      null,
      map(generateMergeApplicationWire({ status: "APPLIED" })),
      map(generateMergeApplicationWire({ status: "RUNNING" })),
    ];

    // WHEN
    const shown = applications.map(isMergeAttemptShown);

    // THEN
    expect(shown).toEqual([false, false, false]);
  });
});

describe("getMergeAttemptPlace", () => {
  test("a refused merge stopped before its first write, and stores no failing objects", () => {
    // GIVEN
    const application = map(REFUSED_BEFORE_FIRST_WRITE);

    // WHEN
    const place = getMergeAttemptPlace(application);

    // THEN
    expect(place).toBe("BEFORE_FIRST_WRITE");
    expect(countFinalCheckFailingObjects(application)).toBe(0);
    expect(countStepsByStatus(application)).toEqual([{ status: "NOT_REACHED", count: 1 }]);
  });

  test("a merge rolled back in the final check counts the objects that failed it", () => {
    // GIVEN
    const application = map(ROLLED_BACK_IN_FINAL_CHECK);

    // WHEN
    const place = getMergeAttemptPlace(application);

    // THEN
    expect(place).toBe("FINAL_CHECK");
    expect(countFinalCheckFailingObjects(application)).toBe(3);
    expect(getFailedStep(application)).toBeNull();
    expect(countStepsByStatus(application)).toEqual([{ status: "ROLLED_BACK", count: 2 }]);
  });

  test("a merge rolled back in a migration names the step that failed", () => {
    // GIVEN
    const application = map(ROLLED_BACK_IN_MIGRATION);

    // WHEN
    const place = getMergeAttemptPlace(application);

    // THEN
    expect(place).toBe("MIGRATION");
    expect(getFailedStep(application)?.schema_change?.version).toBe(2);
    expect(countStepsByStatus(application)).toEqual([
      { status: "ROLLED_BACK", count: 1 },
      { status: "FAILED", count: 1 },
      { status: "NOT_REACHED", count: 1 },
    ]);
  });

  test("a rolled back merge with no failed step or validation has no known place", () => {
    // GIVEN
    const application = map(generateMergeApplicationWire({ status: "ROLLED_BACK" }));

    // WHEN
    const place = getMergeAttemptPlace(application);

    // THEN
    expect(place).toBeNull();
  });
});

describe("getNotAppliedMigrations", () => {
  test("keeps the failed, cancelled and rolled back migrations", () => {
    // GIVEN
    const migrations = (["APPLIED", "FAILED", "CANCELLED", "ROLLED_BACK", "WAITING"] as const).map(
      (status) => generateSchemaChangeMigration({ id: status, status })
    );

    // WHEN
    const notApplied = getNotAppliedMigrations(migrations);

    // THEN
    expect(notApplied.map(({ id }) => id)).toEqual(["FAILED", "CANCELLED", "ROLLED_BACK"]);
  });
});

describe("findRevisionMergeStep", () => {
  test("finds the step of a revision of the branch by its ID, or by its branch and version", () => {
    // GIVEN
    const application = map(ROLLED_BACK_IN_FINAL_CHECK);

    // WHEN
    const steps = [
      findRevisionMergeStep(application, { id: "change-2", version: 2 }, "asset-tag-unique"),
      findRevisionMergeStep(application, { id: "other-id", version: 1 }, "asset-tag-unique"),
      findRevisionMergeStep(application, { id: "x", version: 9 }, "asset-tag-unique"),
    ];

    // THEN
    expect(steps.map((step) => step?.id ?? null)).toEqual(["merge-step-2", "merge-step-1", null]);
  });

  test("does not take a step that applies a schema change of the default branch to the branch", () => {
    // GIVEN
    const application = map(
      generateMergeApplicationWire({}, [
        generateMergeStepWire({
          direction: "DEFAULT_ON_BRANCH",
          schema_change: { id: "change-1", branch: "main", version: 1 },
        }),
      ])
    );

    // WHEN
    const step = findRevisionMergeStep(application, { id: "change-1", version: 1 }, "main");

    // THEN
    expect(step).toBeNull();
  });
});

describe("isCheckedAfterAttempt", () => {
  test("is true only for a check that ran after the last merge that did not change main ended", () => {
    // GIVEN
    const attempt = map(ROLLED_BACK_IN_FINAL_CHECK);
    const applied = map(generateMergeApplicationWire({ status: "APPLIED" }));

    // WHEN
    const results = [
      isCheckedAfterAttempt("2026-12-15T13:00:00Z", attempt),
      isCheckedAfterAttempt("2026-12-15T12:31:30Z", attempt),
      isCheckedAfterAttempt(null, attempt),
      isCheckedAfterAttempt("2026-12-15T13:00:00Z", null),
      isCheckedAfterAttempt("2026-12-15T13:00:00Z", applied),
    ];

    // THEN
    expect(results).toEqual([true, false, false, false, false]);
  });
});
