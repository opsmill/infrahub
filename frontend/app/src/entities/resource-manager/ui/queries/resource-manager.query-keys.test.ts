import { QueryClient } from "@tanstack/react-query";
import { describe, expect, it } from "vitest";

import { resourceManagerQueryKeys } from "@/entities/resource-manager/ui/queries/resource-manager.query-keys";

describe("resourceManagerQueryKeys", () => {
  it("returns base query key for all", () => {
    // WHEN
    const result = resourceManagerQueryKeys.all;

    // THEN
    expect(result).toEqual(["objects", "resource-manager"]);
  });

  it("marks the pool queries stale when the objects are invalidated", async () => {
    // GIVEN
    const queryClient = new QueryClient();
    const poolParams = { poolId: "pool-1", branchName: "main", atDate: null };
    const queryKeys = [
      resourceManagerQueryKeys.ipPool(poolParams),
      resourceManagerQueryKeys.ipPoolUtilization({ ...poolParams, weightedKinds: [] }),
      resourceManagerQueryKeys.numberPool(poolParams),
      resourceManagerQueryKeys.numberPoolUtilization(poolParams),
    ];
    for (const queryKey of queryKeys) {
      queryClient.setQueryData(queryKey, "cached");
    }

    // WHEN
    await queryClient.invalidateQueries({ queryKey: ["objects"] });

    // THEN
    expect(queryKeys.map((queryKey) => queryClient.getQueryState(queryKey)?.isInvalidated)).toEqual(
      [true, true, true, true]
    );
  });
});
