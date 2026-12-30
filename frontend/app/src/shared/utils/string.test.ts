import { describe, expect, it } from "vitest";

import { pluralize } from "./string";

describe("pluralize", () => {
  it.each([
    [0, "0 objects"],
    [1, "1 object"],
    [2, "2 objects"],
  ])("writes the word for a count of %i", (count, expected) => {
    expect(pluralize(count, "object")).toBe(expected);
  });

  it("uses the given suffix", () => {
    expect(pluralize(0, "Prefix", "es")).toBe("0 Prefixes");
  });
});
