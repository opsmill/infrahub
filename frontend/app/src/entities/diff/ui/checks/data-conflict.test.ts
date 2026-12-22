import { describe, expect, test } from "vitest";

import { isDataConflict } from "./data-conflict";

const CONFLICT = {
  id: "conflict-1",
  kind: "InfraDevice",
  name: "description",
  changes: [
    { branch: "main", previous: null, new: 3 },
    { branch: "feature", previous: "old", new: "new" },
  ],
};

describe("isDataConflict", () => {
  test("accepts a conflict whose values are empty or not text", () => {
    // WHEN
    const accepted = isDataConflict(CONFLICT);

    // THEN
    expect(accepted).toBe(true);
  });

  test("rejects a conflict with a change that has no branch", () => {
    // GIVEN
    const conflicts = [
      { ...CONFLICT, changes: [null] },
      { ...CONFLICT, changes: [{ previous: "old", new: "new" }] },
    ];

    // WHEN
    const accepted = conflicts.map(isDataConflict);

    // THEN
    expect(accepted).toEqual([false, false]);
  });
});
