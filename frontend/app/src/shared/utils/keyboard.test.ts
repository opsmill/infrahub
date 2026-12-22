import { describe, expect, test } from "vitest";

import { hasModifierKey } from "./keyboard";

const NoModifier = { shiftKey: false, altKey: false, metaKey: false, ctrlKey: false } as const;

describe("hasModifierKey", () => {
  test("is false when no modifier key is held", () => {
    // GIVEN
    const event = NoModifier;

    // WHEN
    const result = hasModifierKey(event);

    // THEN
    expect(result).toBe(false);
  });

  test.each(["shiftKey", "altKey", "metaKey", "ctrlKey"] as const)(
    "is true when %s is held",
    (modifier) => {
      // GIVEN
      const event = { ...NoModifier, [modifier]: true };

      // WHEN
      const result = hasModifierKey(event);

      // THEN
      expect(result).toBe(true);
    }
  );
});
