import { QueryClient } from "@tanstack/react-query";
import { describe, expect, it } from "vitest";

import { getNextIpAddressAvailableQueryOptions } from "@/entities/ipam/ip-addresses/ui/queries/get-next-ip-address-available.query";

describe("getNextIpAddressAvailableQueryOptions", () => {
  it("is marked stale when the objects are invalidated", async () => {
    // GIVEN
    const queryClient = new QueryClient();
    const { queryKey } = getNextIpAddressAvailableQueryOptions({
      branchName: "main",
      atDate: null,
      parentPrefixId: "prefix-1",
    });
    queryClient.setQueryData(queryKey, "10.0.0.1/24");

    // WHEN
    await queryClient.invalidateQueries({ queryKey: ["objects"] });

    // THEN
    expect(queryClient.getQueryState(queryKey)?.isInvalidated).toBe(true);
  });

  it("keeps one entry per parent prefix, branch and date", () => {
    // GIVEN
    const params = { branchName: "main", atDate: null, parentPrefixId: "prefix-1" };

    // WHEN
    const { queryKey } = getNextIpAddressAvailableQueryOptions(params);

    // THEN
    expect(queryKey).toEqual([
      "objects",
      "main",
      null,
      "nextIpAddressAvailable",
      { parentPrefixId: "prefix-1" },
    ]);
  });
});
