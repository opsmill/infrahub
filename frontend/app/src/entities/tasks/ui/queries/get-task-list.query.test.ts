import { describe, expect, it } from "vitest";

import { getTaskListQueryOptions } from "@/entities/tasks/ui/queries/get-task-list.query";

describe("getTaskListQueryOptions", () => {
  it("fetches the tasks again every time the list is opened", () => {
    // WHEN
    const options = getTaskListQueryOptions({});

    // THEN
    expect(options.staleTime).toBe(0);
  });
});
