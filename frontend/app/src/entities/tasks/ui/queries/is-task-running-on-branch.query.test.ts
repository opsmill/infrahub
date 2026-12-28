import { QueryClient } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { getDefaultQueryStaleTime } from "@/shared/api/query-stale-time";

import { isTaskRunningOnBranch } from "@/entities/tasks/domain/use-cases/is-task-running-on-branch";
import { isTaskRunningOnBranchQueryOptions } from "@/entities/tasks/ui/queries/is-task-running-on-branch.query";

vi.mock("@/entities/tasks/domain/use-cases/is-task-running-on-branch");

// Each test starts long after the changes that the tests before it marked.
let now = Date.now();

const checkTasks = () =>
  new QueryClient().fetchQuery({ ...isTaskRunningOnBranchQueryOptions("main"), retry: false });

describe("isTaskRunningOnBranchQueryOptions", () => {
  beforeEach(() => {
    now += 600_000;
    vi.useFakeTimers({ now });
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("shortens how long the other queries keep their data while a task runs", async () => {
    // GIVEN
    vi.mocked(isTaskRunningOnBranch).mockResolvedValue(true);

    // WHEN
    const isRunning = await checkTasks();

    // THEN
    expect(isRunning).toBe(true);
    expect(getDefaultQueryStaleTime()).toBe(2000);
  });

  it("leaves how long the other queries keep their data unchanged while no task runs", async () => {
    // GIVEN
    vi.mocked(isTaskRunningOnBranch).mockResolvedValue(false);

    // WHEN
    const isRunning = await checkTasks();

    // THEN
    expect(isRunning).toBe(false);
    expect(getDefaultQueryStaleTime()).toBe(30_000);
  });
});
