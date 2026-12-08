import { describe, expect, it } from "vitest";

import { CONFIG } from "@/shared/config/config";

describe("CONFIG.SEARCH_URL", () => {
  it.each(["R&D", "C#", "a+b", "50%25", "ip address"])("sends %s as the whole query", (query) => {
    const url = new URL(CONFIG.SEARCH_URL(query, 5));

    expect(url.searchParams.get("query")).toBe(query);
    expect(url.searchParams.get("limit")).toBe("5");
  });
});
