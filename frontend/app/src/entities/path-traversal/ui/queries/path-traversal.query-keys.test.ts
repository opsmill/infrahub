import { QueryClient } from "@tanstack/react-query";
import { describe, expect, it } from "vitest";

import { pathTraversalQueryKeys } from "@/entities/path-traversal/ui/queries/path-traversal.query-keys";

describe("pathTraversalQueryKeys", () => {
  it("returns base query key for all", () => {
    // WHEN
    const result = pathTraversalQueryKeys.all;

    // THEN
    expect(result).toEqual(["objects", "path-traversal"]);
  });

  it("marks the computed paths stale when the objects are invalidated", async () => {
    // GIVEN
    const queryClient = new QueryClient();
    const queryKeys = [
      pathTraversalQueryKeys.traverse({ sourceId: "device-1", destinationId: "device-2" }),
      pathTraversalQueryKeys.reachable({ sourceId: "device-1", targetKinds: ["InfraDevice"] }),
    ];
    for (const queryKey of queryKeys) {
      queryClient.setQueryData(queryKey, "cached");
    }

    // WHEN
    await queryClient.invalidateQueries({ queryKey: ["objects"] });

    // THEN
    expect(queryKeys.map((queryKey) => queryClient.getQueryState(queryKey)?.isInvalidated)).toEqual(
      [true, true]
    );
  });
});
