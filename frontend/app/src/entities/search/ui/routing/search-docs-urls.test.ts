import { describe, expect, it } from "vitest";

import { getSearchInDocsUrl } from "@/entities/search/ui/routing/search-docs-urls";

describe("getSearchInDocsUrl", () => {
  it.each(["R&D", "C#", "a+b", "50%25", "ip address"])(
    "opens the documentation search with %s as the whole query",
    (search) => {
      // GIVEN
      const expectedPath = "/docs/search";

      // WHEN
      const url = new URL(getSearchInDocsUrl(search));

      // THEN
      expect(url.pathname).toBe(expectedPath);
      expect(url.searchParams.get("q")).toBe(search);
    }
  );
});
