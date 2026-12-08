import { describe, expect, test } from "vitest";

import { getValidatorDetailsQueryOptions } from "./get-validator-details.query";

describe("getValidatorDetailsQueryOptions", () => {
  test("fetches the checks again when the validator finishes a run or the kept check IDs change", () => {
    // GIVEN
    const params = { ids: ["validator-1"], checkIds: ["check-1"] };

    // WHEN
    const key = getValidatorDetailsQueryOptions(params, "2026-12-03T10:00:00Z").queryKey;
    const afterRun = getValidatorDetailsQueryOptions(params, "2026-12-03T11:00:00Z").queryKey;
    const otherChecks = getValidatorDetailsQueryOptions(
      { ...params, checkIds: ["check-2"] },
      "2026-12-03T10:00:00Z"
    ).queryKey;

    // THEN
    expect(afterRun).not.toEqual(key);
    expect(otherChecks).not.toEqual(key);
  });
});
