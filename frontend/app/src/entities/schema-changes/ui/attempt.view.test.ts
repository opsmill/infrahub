import { describe, expect, test } from "vitest";

import { mapToMergeApplication } from "@/entities/schema-changes/api/merge-application.mappers";
import {
  getMergeAttemptSentence,
  getMergeStepRowText,
} from "@/entities/schema-changes/ui/attempt.view";

import {
  generateMergeApplicationWire,
  REFUSED_BEFORE_FIRST_WRITE,
  ROLLED_BACK_IN_FINAL_CHECK,
  ROLLED_BACK_IN_MIGRATION,
} from "../../../../tests/fake/merge-application";

describe("getMergeAttemptSentence", () => {
  test("says how the last merge ended and where it stopped", () => {
    // GIVEN
    const applications = [
      REFUSED_BEFORE_FIRST_WRITE,
      ROLLED_BACK_IN_FINAL_CHECK,
      ROLLED_BACK_IN_MIGRATION,
      generateMergeApplicationWire({ status: "FAILED" }, []),
    ].map(mapToMergeApplication);

    // WHEN
    const sentences = applications.map((application) =>
      getMergeAttemptSentence(application, "main")
    );

    // THEN
    expect(sentences).toEqual([
      "The last merge into main was refused before the first write",
      "The last merge into main was rolled back in the final check: 1 validation failed",
      "The last merge into main was rolled back in a migration of 00002",
      "The last merge into main failed",
    ]);
  });
});

describe("getMergeStepRowText", () => {
  test("says what happened to the schema change, with a reason when the status needs one", () => {
    // GIVEN
    const statuses = ["ROLLED_BACK", "NOT_REACHED", "FAILED"] as const;

    // WHEN
    const [rolledBack, notReached, failed] = statuses.map((status) =>
      getMergeStepRowText(status, "main")
    );

    // THEN
    expect(rolledBack).toEqual({
      title: "Rolled back in the last merge into main",
      reason: "The merge ran this schema change, then undid it: main is unchanged.",
    });
    expect(notReached?.title).toBe("Not reached in the last merge into main");
    expect(failed).toEqual({
      title: "Failed in the last merge into main",
      reason: null,
    });
  });
});
