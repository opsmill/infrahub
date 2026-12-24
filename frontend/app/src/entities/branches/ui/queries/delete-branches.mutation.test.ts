import { QueryClientProvider } from "@tanstack/react-query";
import React from "react";
import { MemoryRouter } from "react-router";
import { toast } from "react-toastify";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { renderHook } from "vitest-browser-react";

import { queryClient } from "@/shared/api/rest/client";
import { store } from "@/shared/stores";

import { branchGitStatusQueryKeys } from "@/entities/branch-git-status/ui/queries/branch-git-status.query-keys";
import { deleteBranches } from "@/entities/branches/domain/use-cases/delete-branches";
import { branchesState } from "@/entities/branches/stores";
import { useNavigateAfterBranchRemoval } from "@/entities/branches/ui/hooks/use-navigate-after-branch-removal";
import { branchesQueryKeys } from "@/entities/branches/ui/queries/branch.query-keys";
import { useDeleteBranchesMutation } from "@/entities/branches/ui/queries/delete-branches.mutation";
import { hasTaskFailed } from "@/entities/tasks/domain/use-cases/has-task-failed";
import { isTaskFinished } from "@/entities/tasks/domain/use-cases/is-task-finished";

import { generateBranch } from "../../../../../tests/fake/branch";

vi.mock("react-toastify", { spy: true });
vi.mock("@/entities/branches/domain/use-cases/delete-branches");
vi.mock("@/entities/branches/ui/hooks/use-navigate-after-branch-removal");
vi.mock("@/entities/tasks/domain/use-cases/has-task-failed");
vi.mock("@/entities/tasks/domain/use-cases/is-task-finished");

const wrapper = ({ children }: { children: React.ReactNode }) =>
  React.createElement(
    MemoryRouter,
    null,
    React.createElement(QueryClientProvider, { client: queryClient }, children)
  );

const initialBranches = store.get(branchesState);
const listedNames = () => store.get(branchesState).map(({ name }) => name);
const toastedMessages = () =>
  vi
    .mocked(toast)
    .mock.calls.map(([alert]) => (alert as React.ReactElement<{ message: string }>).props.message);

describe("useDeleteBranchesMutation", () => {
  const leaveDeletedBranch = vi.fn();

  beforeEach(() => {
    store.set(branchesState, [
      generateBranch({ name: "feature-1" }),
      generateBranch({ name: "feature-2" }),
    ]);
    vi.mocked(useNavigateAfterBranchRemoval).mockReturnValue({
      leaveDeletedBranch,
    } as unknown as ReturnType<typeof useNavigateAfterBranchRemoval>);
    vi.mocked(isTaskFinished).mockResolvedValue(true);
    vi.mocked(hasTaskFailed).mockResolvedValue(false);
  });

  afterEach(() => {
    vi.resetAllMocks();
    vi.restoreAllMocks();
    queryClient.clear();
    store.set(branchesState, initialBranches);
  });

  test("reloads branches and branch Git status once the deletion task ends", async () => {
    // GIVEN
    vi.mocked(deleteBranches).mockResolvedValue({
      accepted: [{ name: "feature-1", taskId: "task-1" }],
      refused: [],
    });
    const invalidateSpy = vi.spyOn(queryClient, "invalidateQueries");
    const { result } = await renderHook(() => useDeleteBranchesMutation(), { wrapper });

    // WHEN
    await result.current.mutateAsync({ names: ["feature-1"], deleteFromGit: false });

    // THEN
    await expect
      .poll(() => invalidateSpy)
      .toHaveBeenCalledWith({ queryKey: branchGitStatusQueryKeys.all });
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: branchesQueryKeys.all });
    expect(toastedMessages()).toEqual([]);
  });

  test("reloads nothing while the deletion task runs", async () => {
    // GIVEN
    vi.mocked(isTaskFinished).mockResolvedValue(false);
    vi.mocked(deleteBranches).mockResolvedValue({
      accepted: [{ name: "feature-1", taskId: "task-1" }],
      refused: [],
    });
    const invalidateSpy = vi.spyOn(queryClient, "invalidateQueries");
    const { result } = await renderHook(() => useDeleteBranchesMutation(), { wrapper });

    // WHEN
    await result.current.mutateAsync({ names: ["feature-1"] });

    // THEN
    await expect.poll(() => vi.mocked(isTaskFinished).mock.calls.length).toBe(1);
    await expect.poll(() => queryClient.isFetching()).toBe(0);
    expect(invalidateSpy).not.toHaveBeenCalled();
    expect(listedNames()).toEqual(["feature-2"]);
  });

  test("leaves only the accepted branches, before removing them from the branch list", async () => {
    // GIVEN
    vi.mocked(deleteBranches).mockResolvedValue({
      accepted: [{ name: "feature-1", taskId: "task-1" }],
      refused: [{ name: "feature-2", reason: "Deletion refused" }],
    });
    const listedWhenLeaving: string[][] = [];
    leaveDeletedBranch.mockImplementation(async () => {
      await Promise.resolve();
      listedWhenLeaving.push(listedNames());
    });
    const { result } = await renderHook(() => useDeleteBranchesMutation(), { wrapper });

    // WHEN
    await result.current.mutateAsync({ names: ["feature-1", "feature-2"] });

    // THEN
    expect(leaveDeletedBranch).toHaveBeenCalledExactlyOnceWith("feature-1");
    expect(listedWhenLeaving).toEqual([["feature-1", "feature-2"]]);
    expect(listedNames()).toEqual(["feature-2"]);
    expect(toastedMessages()).toEqual(["Failed to delete branch: feature-2. Deletion refused"]);
  });

  test("reloads the branches and leaves none when the server refuses every deletion", async () => {
    // GIVEN
    vi.mocked(deleteBranches).mockResolvedValue({
      accepted: [],
      refused: [{ name: "feature-1", reason: "Deletion refused" }],
    });
    const invalidateSpy = vi.spyOn(queryClient, "invalidateQueries");
    const { result } = await renderHook(() => useDeleteBranchesMutation(), { wrapper });

    // WHEN
    await result.current.mutateAsync({ names: ["feature-1"] });

    // THEN
    expect(invalidateSpy).toHaveBeenCalledExactlyOnceWith({ queryKey: branchesQueryKeys.all });
    expect(leaveDeletedBranch).not.toHaveBeenCalled();
    expect(listedNames()).toEqual(["feature-1", "feature-2"]);
  });

  test("reports a deletion whose task fails, and reloads the branches", async () => {
    // GIVEN
    vi.mocked(hasTaskFailed).mockResolvedValue(true);
    vi.mocked(deleteBranches).mockResolvedValue({
      accepted: [{ name: "feature-1", taskId: "task-1" }],
      refused: [],
    });
    const invalidateSpy = vi.spyOn(queryClient, "invalidateQueries");
    const { result } = await renderHook(() => useDeleteBranchesMutation(), { wrapper });

    // WHEN
    await result.current.mutateAsync({ names: ["feature-1"] });

    // THEN
    await expect
      .poll(toastedMessages)
      .toEqual([
        "Failed to delete branch: feature-1. The deletion started but did not finish. Open the task list for details.",
      ]);
    await expect
      .poll(() => invalidateSpy)
      .toHaveBeenCalledWith({ queryKey: branchesQueryKeys.all });
  });
});
