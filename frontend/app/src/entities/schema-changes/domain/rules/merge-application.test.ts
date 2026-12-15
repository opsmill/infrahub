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
    expect(isMergeAttemptShown(map(REFUSED_BEFORE_FIRST_WRITE))).toBe(true);
    expect(isMergeAttemptShown(map(ROLLED_BACK_IN_MIGRATION))).toBe(true);
    expect(isMergeAttemptShown(map(generateMergeApplicationWire({ status: "FAILED" })))).toBe(true);
  });

  test("shows nothing when no merge is stored, or the merge runs or applied", () => {
    expect(isMergeAttemptShown(null)).toBe(false);
    expect(isMergeAttemptShown(map(generateMergeApplicationWire({ status: "APPLIED" })))).toBe(
      false
    );
    expect(isMergeAttemptShown(map(generateMergeApplicationWire({ status: "RUNNING" })))).toBe(
      false
    );
  });
});

describe("getMergeAttemptPlace", () => {
  test("a refused merge stopped before its first write, and stores no failing objects", () => {
    const application = map(REFUSED_BEFORE_FIRST_WRITE);

    expect(getMergeAttemptPlace(application)).toBe("BEFORE_FIRST_WRITE");
    expect(countFinalCheckFailingObjects(application)).toBe(0);
    expect(countStepsByStatus(application)).toEqual([{ status: "NOT_REACHED", count: 1 }]);
  });

  test("a merge rolled back in the final check counts the objects that failed it", () => {
    const application = map(ROLLED_BACK_IN_FINAL_CHECK);

    expect(getMergeAttemptPlace(application)).toBe("FINAL_CHECK");
    expect(countFinalCheckFailingObjects(application)).toBe(3);
    expect(getFailedStep(application)).toBeNull();
    expect(countStepsByStatus(application)).toEqual([{ status: "ROLLED_BACK", count: 2 }]);
  });

  test("a merge rolled back in a migration names the step that failed", () => {
    const application = map(ROLLED_BACK_IN_MIGRATION);

    expect(getMergeAttemptPlace(application)).toBe("MIGRATION");
    expect(getFailedStep(application)?.schema_change?.version).toBe(2);
    expect(countStepsByStatus(application)).toEqual([
      { status: "ROLLED_BACK", count: 1 },
      { status: "FAILED", count: 1 },
      { status: "NOT_REACHED", count: 1 },
    ]);
  });

  test("a rolled back merge with no failed step or validation has no known place", () => {
    expect(
      getMergeAttemptPlace(map(generateMergeApplicationWire({ status: "ROLLED_BACK" })))
    ).toBeNull();
  });
});

describe("getNotAppliedMigrations", () => {
  test("keeps the failed, cancelled and rolled back migrations", () => {
    const migrations = (["APPLIED", "FAILED", "CANCELLED", "ROLLED_BACK", "WAITING"] as const).map(
      (status) => generateSchemaChangeMigration({ id: status, status })
    );

    expect(getNotAppliedMigrations(migrations).map(({ id }) => id)).toEqual([
      "FAILED",
      "CANCELLED",
      "ROLLED_BACK",
    ]);
  });
});

describe("findRevisionMergeStep", () => {
  test("finds the step of a revision of the branch by its ID, or by its branch and version", () => {
    const application = map(ROLLED_BACK_IN_FINAL_CHECK);

    expect(
      findRevisionMergeStep(application, { id: "change-2", version: 2 }, "asset-tag-unique")?.id
    ).toBe("merge-step-2");
    expect(
      findRevisionMergeStep(application, { id: "other-id", version: 1 }, "asset-tag-unique")?.id
    ).toBe("merge-step-1");
    expect(
      findRevisionMergeStep(application, { id: "x", version: 9 }, "asset-tag-unique")
    ).toBeNull();
  });

  test("does not take a step that applies a schema change of the default branch to the branch", () => {
    const application = map(
      generateMergeApplicationWire({}, [
        generateMergeStepWire({
          direction: "DEFAULT_ON_BRANCH",
          schema_change: { id: "change-1", branch: "main", version: 1 },
        }),
      ])
    );

    expect(findRevisionMergeStep(application, { id: "change-1", version: 1 }, "main")).toBeNull();
  });
});

describe("isCheckedAfterAttempt", () => {
  test("is true only for a check that ran after the last merge that did not change main ended", () => {
    const attempt = map(ROLLED_BACK_IN_FINAL_CHECK);

    expect(isCheckedAfterAttempt("2026-12-15T13:00:00Z", attempt)).toBe(true);
    expect(isCheckedAfterAttempt("2026-12-15T12:31:30Z", attempt)).toBe(false);
    expect(isCheckedAfterAttempt(null, attempt)).toBe(false);
    expect(isCheckedAfterAttempt("2026-12-15T13:00:00Z", null)).toBe(false);
    expect(
      isCheckedAfterAttempt(
        "2026-12-15T13:00:00Z",
        map(generateMergeApplicationWire({ status: "APPLIED" }))
      )
    ).toBe(false);
  });
});
