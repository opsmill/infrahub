import { describe, expect, test } from "vitest";

import { checkTaskDetailsQueryOptions } from "./check-task-details.query";
import {
  getBranchFailedTaskCountQueryOptions,
  getBranchTasksQueryOptions,
} from "./get-branch-tasks.query";
import { getTaskCountQueryOptions } from "./get-task-count.query";
import { getTaskDetailsQueryOptions } from "./get-task-details.query";
import { getTaskDetailsTitleQueryOptions } from "./get-task-details-title.query";
import { getTasksHomepageQueryOptions } from "./get-tasks-homepage.query";
import { isTaskRunningOnBranchQueryOptions } from "./is-task-running-on-branch.query";

describe("task queries", () => {
  test.each([
    { name: "check", options: checkTaskDetailsQueryOptions({ ids: ["task-1"] }) },
    { name: "count", options: getTaskCountQueryOptions({}) },
    { name: "details", options: getTaskDetailsQueryOptions({ ids: ["task-1"] }) },
    { name: "title", options: getTaskDetailsTitleQueryOptions({ ids: ["task-1"] }) },
    {
      name: "branch page",
      options: getBranchTasksQueryOptions({ branchName: "main", offset: 10, limit: 10 }),
    },
    {
      name: "failed count of a branch",
      options: getBranchFailedTaskCountQueryOptions({ branchName: "main" }),
    },
    { name: "running check", options: isTaskRunningOnBranchQueryOptions("main") },
    { name: "homepage", options: getTasksHomepageQueryOptions({ branchName: "main" }) },
  ])("the $name keeps a task state for 2 seconds only", ({ options }) => {
    expect(options.staleTime).toBe(2000);
  });
});
