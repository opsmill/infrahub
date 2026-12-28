import { describe, expect, test } from "vitest";

import { useSearchResultsUrl } from "@/entities/search/ui/routing/search-results-urls";

import { renderUrlHook } from "../../../../../tests/components/render-url-hook";

describe("useSearchResultsUrl", () => {
  test("leaves out case sensitivity when the search ignores case", async () => {
    // GIVEN
    const getSearchResultsUrl = await renderUrlHook(useSearchResultsUrl);

    // WHEN
    const url = getSearchResultsUrl({ search: "atl", caseSensitive: false });

    // THEN
    expect(url).toBe("/search?q=atl");
  });

  test("keeps case sensitivity when the search uses it", async () => {
    // GIVEN
    const getSearchResultsUrl = await renderUrlHook(useSearchResultsUrl);

    // WHEN
    const url = getSearchResultsUrl({ search: "atl", caseSensitive: true });

    // THEN
    expect(url).toBe("/search?q=atl&case_sensitive=true");
  });

  test("keeps the branch and the time of the current page", async () => {
    // GIVEN
    const getSearchResultsUrl = await renderUrlHook(useSearchResultsUrl, {
      branch: "feature",
      at: new Date("2026-11-01"),
    });

    // WHEN
    const url = getSearchResultsUrl({ search: "atl", caseSensitive: false });

    // THEN
    expect(url).toBe("/search?q=atl&branch=feature&at=2026-11-01T00%3A00%3A00.000Z");
  });

  test("keeps characters that have a meaning in a URL as part of the search text", async () => {
    // GIVEN
    const getSearchResultsUrl = await renderUrlHook(useSearchResultsUrl);

    // WHEN
    const url = new URL(
      getSearchResultsUrl({ search: "a&b=c #d?", caseSensitive: false }),
      window.location.origin
    );

    // THEN
    expect([...url.searchParams]).toEqual([["q", "a&b=c #d?"]]);
  });
});
