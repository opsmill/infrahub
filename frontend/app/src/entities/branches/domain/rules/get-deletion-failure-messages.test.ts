import { describe, expect, it } from "vitest";

import { getDeletionFailureMessages } from "@/entities/branches/domain/rules/get-deletion-failure-messages";

describe("getDeletionFailureMessages", () => {
  it("names the branch and the reason", () => {
    // GIVEN
    const failures = [{ name: "feature", reason: "Not allowed" }];

    // WHEN
    const messages = getDeletionFailureMessages(failures);

    // THEN
    expect(messages).toEqual(["Failed to delete branch: feature. Not allowed"]);
  });

  it("groups the branches that failed for the same reason and separates the others", () => {
    // GIVEN
    const failures = [
      { name: "feature-1", reason: "Not allowed" },
      { name: "feature-2", reason: "Being merged" },
      { name: "feature-3", reason: "Not allowed" },
    ];

    // WHEN
    const messages = getDeletionFailureMessages(failures);

    // THEN
    expect(messages).toEqual([
      "Failed to delete branches: feature-1, feature-3. Not allowed",
      "Failed to delete branch: feature-2. Being merged",
    ]);
  });

  it("names the branch alone when the reason is not known", () => {
    // GIVEN
    const failures = [{ name: "feature", reason: null }];

    // WHEN
    const messages = getDeletionFailureMessages(failures);

    // THEN
    expect(messages).toEqual(["Failed to delete branch: feature"]);
  });
});
