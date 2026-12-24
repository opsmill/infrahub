import { describe, expect, test } from "vitest";

import { plural } from "./schema-change.view";
import { getEffectWords } from "./schema-change-operation-row.view";

describe("the words for what an operation did", () => {
  test.each([
    ["FAILED" as const, 2, "failure recorded"],
    ["CHANGED_DATA" as const, 2, "2 migrations"],
    ["NO_MIGRATION" as const, 0, "no migration"],
  ])("say %s with %i migrations as %s", (effect, migrationCount, expected) => {
    // GIVEN
    const input = { effect, migrationCount };

    // WHEN
    const words = getEffectWords(input.effect, input.migrationCount);

    // THEN
    expect(words).toBe(expected);
  });
});

describe("plural", () => {
  test.each([
    [1, "object"],
    [2, "objects"],
  ])("gives the word for %i", (count, expected) => {
    // GIVEN
    const singular = "object";

    // WHEN
    const word = plural(count, singular);

    // THEN
    expect(word).toBe(expected);
  });
});
