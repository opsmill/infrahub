import { QueryClientProvider } from "@tanstack/react-query";
import React from "react";
import { afterEach, describe, expect, onTestFinished, test, vi } from "vitest";
import { renderHook } from "vitest-browser-react";

import { queryClient } from "@/shared/api/rest/client";
import { store } from "@/shared/stores";

import { branchGitStatusQueryKeys } from "@/entities/branch-git-status/ui/queries/branch-git-status.query-keys";
import { deleteBranches } from "@/entities/branches/domain/use-cases/delete-branches";
import { branchesState } from "@/entities/branches/stores";
import {
  branchesQueryKeys,
  DELETE_BRANCHES_MUTATION_KEY,
} from "@/entities/branches/ui/queries/branch.query-keys";
import { useDeleteBranchesMutation } from "@/entities/branches/ui/queries/delete-branches.mutation";

import { generateBranch } from "../../../../../tests/fake/branch";

vi.mock("@/entities/branches/domain/use-cases/delete-branches");

const wrapper = ({ children }: { children: React.ReactNode }) =>
  React.createElement(QueryClientProvider, { client: queryClient }, children);

afterEach(() => {
  vi.restoreAllMocks();
  queryClient.clear();
});

describe("useDeleteBranchesMutation", () => {
  test("invalidates branches and branch Git status once the deletion succeeds", async () => {
    // GIVEN
    vi.mocked(deleteBranches).mockResolvedValue({ deleted: ["feature-1"], failed: [] });
    const invalidateSpy = vi.spyOn(queryClient, "invalidateQueries");
    const { result } = await renderHook(() => useDeleteBranchesMutation(), { wrapper });

    // WHEN
    await result.current.mutateAsync({ names: ["feature-1"], deleteFromGit: false });

    // THEN
    await expect
      .poll(() => invalidateSpy)
      .toHaveBeenCalledWith({ queryKey: branchGitStatusQueryKeys.all });
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: branchesQueryKeys.all });
  });

  test("leaves only the deleted branches, before removing them from the branch list", async () => {
    // GIVEN
    const initialBranches = store.get(branchesState);
    onTestFinished(() => store.set(branchesState, initialBranches));
    store.set(branchesState, [
      generateBranch({ name: "feature-1" }),
      generateBranch({ name: "feature-2" }),
    ]);
    vi.mocked(deleteBranches).mockResolvedValue({
      deleted: ["feature-1"],
      failed: [{ name: "feature-2", reason: "Deletion refused" }],
    });
    const left: Array<{ branchName: string; listed: string[]; mutating: number }> = [];
    const leaveDeletedBranch = async (branchName: string) => {
      await Promise.resolve();
      left.push({
        branchName,
        listed: store.get(branchesState).map(({ name }) => name),
        mutating: queryClient.isMutating({ mutationKey: DELETE_BRANCHES_MUTATION_KEY }),
      });
    };
    const { result } = await renderHook(() => useDeleteBranchesMutation({ leaveDeletedBranch }), {
      wrapper,
    });

    // WHEN
    await result.current.mutateAsync({ names: ["feature-1", "feature-2"] });

    // THEN
    expect(left).toEqual([
      { branchName: "feature-1", listed: ["feature-1", "feature-2"], mutating: 1 },
    ]);
    expect(store.get(branchesState).map(({ name }) => name)).toEqual(["feature-2"]);
  });

  test("reloads the branches when no branch could be deleted", async () => {
    // GIVEN
    vi.mocked(deleteBranches).mockResolvedValue({
      deleted: [],
      failed: [{ name: "feature-1", reason: "Deletion refused" }],
    });
    const invalidateSpy = vi.spyOn(queryClient, "invalidateQueries");
    const { result } = await renderHook(() => useDeleteBranchesMutation(), { wrapper });

    // WHEN
    await result.current.mutateAsync({ names: ["feature-1"] });

    // THEN
    expect(invalidateSpy).toHaveBeenCalledExactlyOnceWith({ queryKey: branchesQueryKeys.all });
  });
});
