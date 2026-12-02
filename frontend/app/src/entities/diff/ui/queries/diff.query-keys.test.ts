import { QueryClient } from "@tanstack/react-query";
import { describe, expect, it } from "vitest";

import {
  artifactContentDiffKeys,
  diffCommentsKeys,
  diffThreadKeys,
  fileContentDiffKeys,
} from "@/entities/diff/ui/queries/diff.query-keys";

describe("diff query keys of the comment threads", () => {
  it("marks the threads and comments of a proposed change stale when the objects are invalidated", async () => {
    // GIVEN
    const queryClient = new QueryClient();
    const queryKeys = [
      diffCommentsKeys.detail({ proposedChangeId: "pc-1", objectPath: "data/device-1" }),
      diffThreadKeys.detail({ proposedChangeId: "pc-1", objectPath: "data/device-1" }),
      artifactContentDiffKeys.detail({ proposedChangeId: "pc-1" }),
      fileContentDiffKeys.detail({ proposedChangeId: "pc-1" }),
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
