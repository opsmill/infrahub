import { describe, expect, it } from "vitest";

import { CONFIG } from "@/shared/config/config";

const QUERIES_WITH_URL_CHARACTERS = ["R&D", "C#", "a+b", "50%25", "ip address"];

describe("CONFIG.SEARCH_URL", () => {
  it.each(QUERIES_WITH_URL_CHARACTERS)("sends %s as the whole query", (query) => {
    // GIVEN
    const limit = 5;

    // WHEN
    const url = new URL(CONFIG.SEARCH_URL(query, limit));

    // THEN
    expect(url.searchParams.get("query")).toBe(query);
    expect(url.searchParams.get("limit")).toBe("5");
  });
});

describe("CONFIG.DOCS_SEARCH_URL", () => {
  it.each(QUERIES_WITH_URL_CHARACTERS)(
    "opens the documentation search with %s as the whole query",
    (query) => {
      // GIVEN
      const expectedPath = "/docs/search";

      // WHEN
      const url = new URL(CONFIG.DOCS_SEARCH_URL(query));

      // THEN
      expect(url.pathname).toBe(expectedPath);
      expect(url.searchParams.get("q")).toBe(query);
    }
  );
});
