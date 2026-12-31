import { QueryClientProvider } from "@tanstack/react-query";
import React from "react";
import { toast } from "react-toastify";
import { afterEach, describe, expect, test, vi } from "vitest";
import { renderHook } from "vitest-browser-react";

import { queryClient } from "@/shared/api/rest/client";
import { ALERT_TYPES } from "@/shared/components/ui/alert";

import { clearSessionCache } from "@/entities/authentication/ui/queries/clear-session-cache";
import { branchGitStatusQueryKeys } from "@/entities/branch-git-status/ui/queries/branch-git-status.query-keys";
import { mergeBranch } from "@/entities/branches/domain/use-cases/merge-branch";
import { branchesQueryKeys } from "@/entities/branches/ui/queries/branch.query-keys";
import { useMergeBranch } from "@/entities/branches/ui/queries/merge-branch.mutation";
import { hasTaskFailed } from "@/entities/tasks/domain/use-cases/has-task-failed";
import { isTaskFinished } from "@/entities/tasks/domain/use-cases/is-task-finished";
import { tasksQueryKeys } from "@/entities/tasks/ui/queries/tasks.query-keys";

import { deferred } from "../../../../../tests/helpers/deferred";

vi.mock("@/entities/branches/domain/use-cases/merge-branch");
vi.mock("@/entities/tasks/domain/use-cases/is-task-finished");
vi.mock("@/entities/tasks/domain/use-cases/has-task-failed");
vi.mock("react-toastify", { spy: true });

const wrapper = ({ children }: { children: React.ReactNode }) =>
  React.createElement(QueryClientProvider, { client: queryClient }, children);

afterEach(() => {
  vi.restoreAllMocks();
  vi.resetAllMocks();
  queryClient.clear();
});

describe("useMergeBranch", () => {
  test("invalidates branches, tasks and branch Git status once the merge succeeds", async () => {
    // GIVEN
    vi.mocked(isTaskFinished).mockResolvedValue(false);
    vi.mocked(mergeBranch).mockResolvedValue({ ok: true, taskId: "task-1" });
    const invalidateSpy = vi.spyOn(queryClient, "invalidateQueries");
    const { result } = await renderHook(() => useMergeBranch(), { wrapper });

    // WHEN
    await result.current.mutateAsync({ branchName: "feature-1" });

    // THEN
    await expect
      .poll(() => invalidateSpy)
      .toHaveBeenCalledWith({ queryKey: branchGitStatusQueryKeys.all });
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: branchesQueryKeys.all });
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: tasksQueryKeys.all });
  });

  test.each([
    { result: "failed", severity: ALERT_TYPES.ERROR, message: "merge of branch feature-1 failed" },
    {
      result: "unknown",
      severity: ALERT_TYPES.WARNING,
      message: "could not check whether branch feature-1 was merged",
    },
  ])(
    "reports a $result result after leaving the page",
    async ({ result: outcome, severity, message }) => {
      vi.mocked(mergeBranch).mockResolvedValue({ ok: true, taskId: "task-1" });
      vi.mocked(isTaskFinished).mockResolvedValue(true);
      if (outcome === "failed") vi.mocked(hasTaskFailed).mockResolvedValue(true);
      else vi.mocked(hasTaskFailed).mockRejectedValue(new Error("Offline"));
      const { result, unmount } = await renderHook(() => useMergeBranch(), { wrapper });
      const accepted = result.current.mutateAsync({ branchName: "feature-1" });
      await unmount();
      await accepted;
      await expect
        .poll(() => toast)
        .toHaveBeenCalledExactlyOnceWith(
          expect.objectContaining({
            props: expect.objectContaining({
              type: severity,
              message: expect.stringContaining(message),
            }),
          })
        );
    }
  );

  test("refreshes every query when the merge ends after the user left the page", async () => {
    // GIVEN data read from the branch and a merge that is still running
    const queryKeys = [["objects", "main", null, "InfraDevice"], branchesQueryKeys.all];
    const refreshed = () =>
      queryKeys.filter((queryKey) => queryClient.getQueryState(queryKey)?.isInvalidated);
    const ended = deferred<boolean>();
    vi.mocked(mergeBranch).mockResolvedValue({ ok: true, taskId: "task-1" });
    vi.mocked(isTaskFinished).mockReturnValue(ended.promise);
    vi.mocked(hasTaskFailed).mockResolvedValue(false);
    const { result, unmount } = await renderHook(() => useMergeBranch(), { wrapper });
    await result.current.mutateAsync({ branchName: "feature-1" });
    await unmount();
    for (const queryKey of queryKeys) queryClient.setQueryData(queryKey, "loaded during the merge");
    expect(refreshed()).toEqual([]);

    // WHEN
    ended.resolve(true);

    // THEN
    await expect.poll(refreshed).toEqual(queryKeys);
    expect(isTaskFinished).toHaveBeenCalledOnce();
  });

  test("ignores a merge accepted after the session cache was cleared", async () => {
    const response = deferred<Awaited<ReturnType<typeof mergeBranch>>>();
    vi.mocked(mergeBranch).mockReturnValue(response.promise);
    const { result } = await renderHook(() => useMergeBranch(), { wrapper });
    const pending = result.current.mutateAsync({ branchName: "previous" });
    await expect.poll(() => mergeBranch).toHaveBeenCalledOnce();
    clearSessionCache(queryClient);
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");
    response.resolve({ ok: true, taskId: "previous-task" });
    await pending;
    expect(isTaskFinished).not.toHaveBeenCalled();
    const refreshes = invalidate.mock.calls.filter(([filters]) => filters?.refetchType !== "none");
    expect(refreshes).toEqual([]);
    expect(toast).not.toHaveBeenCalled();
  });

  test("stops checking a merge when the session ends", async () => {
    vi.mocked(mergeBranch).mockResolvedValue({ ok: true, taskId: "task-1" });
    vi.mocked(isTaskFinished).mockResolvedValue(false);
    const { result } = await renderHook(() => useMergeBranch(), { wrapper });
    await result.current.mutateAsync({ branchName: "feature-1" });
    await expect.poll(() => isTaskFinished).toHaveBeenCalledOnce();
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");
    clearSessionCache(queryClient);
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(hasTaskFailed).not.toHaveBeenCalled();
    expect(toast).not.toHaveBeenCalled();
    expect(invalidate).not.toHaveBeenCalled();
  });
});
