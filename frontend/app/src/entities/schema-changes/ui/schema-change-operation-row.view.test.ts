import { describe, expect, test } from "vitest";

import { plural } from "./schema-change.view";
import { getEffectWords } from "./schema-change-operation-row.view";

describe("the words for what an operation did", () => {
  test.each([
    ["FAILED" as const, 2, "failed"],
    ["CHANGED_DATA" as const, 2, "2 migrations"],
    ["NO_MIGRATION" as const, 0, "no migration"],
  ])("say %s with %i migrations as %s", (effect, migrationCount, expected) => {
    // WHEN
    const words = getEffectWords(effect, migrationCount);

    // THEN
    expect(words).toBe(expected);
  });
});

describe("plural", () => {
  test.each([
    [1, "object"],
    [2, "objects"],
  ])("gives the word for %i", (count, expected) => {
    // WHEN
    const word = plural(count, "object");

    // THEN
    expect(word).toBe(expected);
  });
});
