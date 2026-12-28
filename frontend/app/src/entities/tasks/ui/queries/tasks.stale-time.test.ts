import { describe, expect, test } from "vitest";

import { checkTaskDetailsQueryOptions } from "./check-task-details.query";
import { getTaskCountQueryOptions } from "./get-task-count.query";
import { getTaskDetailsQueryOptions } from "./get-task-details.query";
import { getTaskDetailsTitleQueryOptions } from "./get-task-details-title.query";
import { getTasksHomepageQueryOptions } from "./get-tasks-homepage.query";

describe("task queries", () => {
  test.each([
    { name: "check", options: checkTaskDetailsQueryOptions({ ids: ["task-1"] }) },
    { name: "count", options: getTaskCountQueryOptions({}) },
    { name: "details", options: getTaskDetailsQueryOptions({ ids: ["task-1"] }) },
    { name: "title", options: getTaskDetailsTitleQueryOptions({ ids: ["task-1"] }) },
    { name: "homepage", options: getTasksHomepageQueryOptions({ branchName: "main" }) },
  ])(
    "the $name keeps a task state for 2 seconds only, also while nothing changes in this browser",
    ({ options }) => {
      expect(options.staleTime).toBe(2000);
    }
  );
});
