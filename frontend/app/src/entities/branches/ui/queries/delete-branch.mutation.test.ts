import { QueryClientProvider } from "@tanstack/react-query";
import React from "react";
import { afterEach, describe, expect, onTestFinished, test, vi } from "vitest";
import { renderHook } from "vitest-browser-react";

import { queryClient } from "@/shared/api/rest/client";
import { store } from "@/shared/stores";

import { branchGitStatusQueryKeys } from "@/entities/branch-git-status/ui/queries/branch-git-status.query-keys";
import { deleteBranch } from "@/entities/branches/domain/use-cases/delete-branch";
import { branchesState } from "@/entities/branches/stores";
import { branchesQueryKeys } from "@/entities/branches/ui/queries/branch.query-keys";
import { useDeleteBranchMutation } from "@/entities/branches/ui/queries/delete-branch.mutation";

import { generateBranch } from "../../../../../tests/fake/branch";

vi.mock("@/entities/branches/domain/use-cases/delete-branch");

const wrapper = ({ children }: { children: React.ReactNode }) =>
  React.createElement(QueryClientProvider, { client: queryClient }, children);

afterEach(() => {
  vi.restoreAllMocks();
  queryClient.clear();
});

describe("useDeleteBranchMutation", () => {
  test("invalidates branches and branch Git status once the deletion succeeds", async () => {
    // GIVEN
    vi.mocked(deleteBranch).mockResolvedValue("feature-1");
    const invalidateSpy = vi.spyOn(queryClient, "invalidateQueries");
    const { result } = await renderHook(() => useDeleteBranchMutation(), { wrapper });

    // WHEN
    await result.current.mutateAsync({ name: "feature-1" });

    // THEN
    await expect
      .poll(() => invalidateSpy)
      .toHaveBeenCalledWith({ queryKey: branchGitStatusQueryKeys.all });
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: branchesQueryKeys.all });
  });

  test("leaves the deleted branch before removing it from the branch list", async () => {
    // GIVEN
    const initialBranches = store.get(branchesState);
    onTestFinished(() => store.set(branchesState, initialBranches));
    store.set(branchesState, [generateBranch({ name: "feature-1" })]);
    vi.mocked(deleteBranch).mockResolvedValue("feature-1");
    const listedWhenLeaving: string[][] = [];
    const leaveDeletedBranch = async () => {
      await Promise.resolve();
      listedWhenLeaving.push(store.get(branchesState).map(({ name }) => name));
    };
    const { result } = await renderHook(() => useDeleteBranchMutation({ leaveDeletedBranch }), {
      wrapper,
    });

    // WHEN
    await result.current.mutateAsync({ name: "feature-1" });

    // THEN
    expect(listedWhenLeaving).toEqual([["feature-1"]]);
    expect(store.get(branchesState)).toEqual([]);
  });

  test("reloads the branches and stays on the branch when the deletion fails", async () => {
    // GIVEN
    vi.mocked(deleteBranch).mockRejectedValue(new Error("Deletion refused"));
    const invalidateSpy = vi.spyOn(queryClient, "invalidateQueries");
    const leaveDeletedBranch = vi.fn();
    const { result } = await renderHook(() => useDeleteBranchMutation({ leaveDeletedBranch }), {
      wrapper,
    });

    // WHEN
    const deletion = result.current.mutateAsync({ name: "feature-1" });

    // THEN
    await expect(deletion).rejects.toThrow("Deletion refused");
    expect(invalidateSpy).toHaveBeenCalledExactlyOnceWith({ queryKey: branchesQueryKeys.all });
    expect(leaveDeletedBranch).not.toHaveBeenCalled();
  });
});
