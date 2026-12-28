import { expect, test } from "vitest";

import { getNumberPoolQueryOptions } from "./get-number-pool.query";

test("an edit form does not start from the ranges of a number pool loaded more than 2 seconds ago", () => {
  // WHEN
  const options = getNumberPoolQueryOptions({ poolId: "pool-1", branchName: "main" });

  // THEN
  expect(options.staleTime).toBe(2000);
});
