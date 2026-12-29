import { describe, expect, it } from "vitest";

import { getTaskListInfiniteQueryOptions } from "@/entities/tasks/ui/queries/get-task-list.query";

describe("getTaskListInfiniteQueryOptions", () => {
  it("keeps the tasks for 2 seconds only", () => {
    // WHEN
    const options = getTaskListInfiniteQueryOptions({});

    // THEN
    expect(options.staleTime).toBe(2000);
  });
});
