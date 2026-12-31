import { QueryClient } from "@tanstack/react-query";
import { describe, expect, it } from "vitest";

import { getNextIpPrefixAvailableQueryOptions } from "@/entities/ipam/ip-prefixes/ui/queries/get-next-ip-prefix-available.query";

describe("getNextIpPrefixAvailableQueryOptions", () => {
  it("is marked stale when the objects are invalidated", async () => {
    // GIVEN
    const queryClient = new QueryClient();
    const { queryKey } = getNextIpPrefixAvailableQueryOptions({
      branchName: "main",
      atDate: null,
      parentPrefixId: "prefix-1",
    });
    queryClient.setQueryData(queryKey, "10.0.0.0/25");

    // WHEN
    await queryClient.invalidateQueries({ queryKey: ["objects"] });

    // THEN
    expect(queryClient.getQueryState(queryKey)?.isInvalidated).toBe(true);
  });

  it("keeps one entry per parent prefix, branch and date", () => {
    // GIVEN
    const params = { branchName: "main", atDate: null, parentPrefixId: "prefix-1" };

    // WHEN
    const { queryKey } = getNextIpPrefixAvailableQueryOptions(params);

    // THEN
    expect(queryKey).toEqual([
      "objects",
      "main",
      null,
      "nextIpPrefixAvailable",
      { parentPrefixId: "prefix-1" },
    ]);
  });
});
