import { describe, expect, it } from "vitest";

import { buildHref } from "./build-href";

describe("buildHref", () => {
  const defaults = { branch: "feature/a", at: "yesterday" };
  it("keeps repeated destination parameters and the fragment", () => {
    expect(buildHref("/items?tag=a&tag=b&branch=other#tab", defaults)).toBe(
      "/items?tag=a&tag=b&branch=other&at=yesterday#tab"
    );
  });
  it("can override a destination or remove a parameter entirely", () => {
    expect(buildHref("/items?branch=other&at=then", defaults, { branch: "a+b", at: null })).toBe(
      "/items?branch=a%2Bb"
    );
    expect(buildHref("/items?branch=other", defaults, { branch: null, at: null })).toBe("/items");
  });
  it("keeps a relative path relative and encodes values once", () => {
    expect(buildHref("children", defaults, { at: null, term: "a & b" })).toBe(
      "children?branch=feature%2Fa&term=a+%26+b"
    );
  });
  it.each(["https://example.org/a", "//example.org/a", "mailto:user@example.org", "blob:abc", ""])(
    "does not add context to %s",
    (path) => {
      expect(buildHref(path, defaults)).toBe(path);
    }
  );
});
