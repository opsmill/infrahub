import { QueryClientProvider } from "@tanstack/react-query";
import React from "react";
import { afterEach, describe, expect, test, vi } from "vitest";
import { renderHook } from "vitest-browser-react";

import { queryClient } from "@/shared/api/rest/client";

import { useRefreshQueriesOnTaskEnd } from "@/entities/branches/ui/hooks/use-refresh-queries-on-task-end";
import { isTaskFinished } from "@/entities/tasks/domain/use-cases/is-task-finished";

vi.mock("@/entities/tasks/domain/use-cases/is-task-finished");

const wrapper = ({ children }: { children: React.ReactNode }) =>
  React.createElement(QueryClientProvider, { client: queryClient }, children);

const CACHED_QUERY_KEYS = [
  ["branch-git-status", "repositories", { branchName: "feature-1" }],
  ["branches", "feature-1"],
  ["objects", "main", null, "InfraDevice"],
  ["schema", "hash", { branchName: "main", atDate: null }],
];

const invalidatedQueryKeys = () =>
  CACHED_QUERY_KEYS.filter((queryKey) => queryClient.getQueryState(queryKey)?.isInvalidated);

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.resetAllMocks();
  queryClient.clear();
});

describe("useRefreshQueriesOnTaskEnd", () => {
  test("checks nothing until a task is known", async () => {
    // WHEN
    await renderHook(() => useRefreshQueriesOnTaskEnd(null), { wrapper });

    // THEN
    expect(isTaskFinished).not.toHaveBeenCalled();
  });

  test("marks the cached queries stale when the task ends after the user has left the page that started it", async () => {
    // GIVEN
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.mocked(isTaskFinished).mockResolvedValueOnce(false).mockResolvedValue(true);
    for (const queryKey of CACHED_QUERY_KEYS) {
      queryClient.setQueryData(queryKey, "cached");
    }
    const page = await renderHook(() => useRefreshQueriesOnTaskEnd("task-left-behind"), {
      wrapper,
    });
    await expect.poll(() => vi.mocked(isTaskFinished).mock.calls.length).toBe(1);

    // WHEN
    await page.unmount();
    await vi.advanceTimersByTimeAsync(5000);

    // THEN
    await expect.poll(() => invalidatedQueryKeys()).toEqual(CACHED_QUERY_KEYS);
  });

  test("marks every cached query stale once when the task ends, then stops checking", async () => {
    // GIVEN cached queries and a task that ends on the second check
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.mocked(isTaskFinished).mockResolvedValueOnce(false).mockResolvedValue(true);
    for (const queryKey of CACHED_QUERY_KEYS) {
      queryClient.setQueryData(queryKey, "cached");
    }
    const invalidateSpy = vi.spyOn(queryClient, "invalidateQueries");

    // WHEN the task is still running
    await renderHook(() => useRefreshQueriesOnTaskEnd("task-1"), { wrapper });
    await expect.poll(() => vi.mocked(isTaskFinished).mock.calls.length).toBe(1);

    // THEN the cached queries are left alone
    expect(invalidatedQueryKeys()).toEqual([]);

    // WHEN the next check finds the task ended
    await vi.advanceTimersByTimeAsync(5000);

    // THEN every cached query is marked stale
    await expect.poll(() => invalidatedQueryKeys()).toEqual(CACHED_QUERY_KEYS);
    expect(isTaskFinished).toHaveBeenCalledWith({ taskId: "task-1" });

    // WHEN more time passes
    await vi.advanceTimersByTimeAsync(15_000);

    // THEN the task is not checked again and the queries are not refreshed again
    expect(isTaskFinished).toHaveBeenCalledTimes(2);
    expect(invalidateSpy).toHaveBeenCalledTimes(1);
  });
});
