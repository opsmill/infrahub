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
    expect(getMergeAttemptSentence(mapToMergeApplication(REFUSED_BEFORE_FIRST_WRITE), "main")).toBe(
      "The last merge into main was refused before the first write"
    );
    expect(getMergeAttemptSentence(mapToMergeApplication(ROLLED_BACK_IN_FINAL_CHECK), "main")).toBe(
      "The last merge into main was rolled back in the final check: 3 objects failed"
    );
    expect(getMergeAttemptSentence(mapToMergeApplication(ROLLED_BACK_IN_MIGRATION), "main")).toBe(
      "The last merge into main was rolled back in a migration of 00002"
    );
    expect(
      getMergeAttemptSentence(
        mapToMergeApplication(generateMergeApplicationWire({ status: "FAILED" }, [])),
        "main"
      )
    ).toBe("The last merge into main failed");
  });
});

describe("getMergeStepRowText", () => {
  test("says what happened to the schema change, with a reason when the status needs one", () => {
    expect(getMergeStepRowText("ROLLED_BACK", "main")).toEqual({
      title: "Rolled back in the last merge into main",
      reason: "The merge ran this schema change, then undid it: main is unchanged.",
    });
    expect(getMergeStepRowText("NOT_REACHED", "main").title).toBe(
      "Not reached in the last merge into main"
    );
    expect(getMergeStepRowText("FAILED", "main")).toEqual({
      title: "Failed in the last merge into main",
      reason: null,
    });
  });
});
