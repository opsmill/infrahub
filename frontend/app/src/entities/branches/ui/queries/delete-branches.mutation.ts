import { useMutation } from "@tanstack/react-query";

import { queryClient } from "@/shared/api/rest/client";
import { store } from "@/shared/stores";

import { branchGitStatusQueryKeys } from "@/entities/branch-git-status/ui/queries/branch-git-status.query-keys";
import { deleteBranches } from "@/entities/branches/domain/use-cases/delete-branches";
import { branchesState } from "@/entities/branches/stores";
import {
  branchesQueryKeys,
  DELETE_BRANCHES_MUTATION_KEY,
} from "@/entities/branches/ui/queries/branch.query-keys";
import { getBranchesInfiniteQueryOptions } from "@/entities/branches/ui/queries/get-branches.query";

interface UseDeleteBranchesMutationOptions {
  leaveDeletedBranch?: (branchName: string) => void | Promise<void>;
}

export function useDeleteBranchesMutation({
  leaveDeletedBranch,
}: UseDeleteBranchesMutationOptions = {}) {
  return useMutation({
    mutationKey: DELETE_BRANCHES_MUTATION_KEY,
    mutationFn: deleteBranches,
    onSuccess: async (result) => {
      if (result.deleted.length === 0) {
        queryClient.invalidateQueries({ queryKey: branchesQueryKeys.all });
        return;
      }

      // A URL that still names the branch once the list drops it is reported to the user as an error.
      for (const branchName of result.deleted) await leaveDeletedBranch?.(branchName);

      store.set(branchesState, (prev) => prev.filter((b) => !result.deleted.includes(b.name)));

      const { queryKey } = getBranchesInfiniteQueryOptions();
      queryClient.setQueryData(queryKey, (oldData) => {
        if (!oldData) return oldData;

        return {
          ...oldData,
          pages: oldData.pages.map((page) =>
            page.filter((branch) => !result.deleted.includes(branch.name))
          ),
        };
      });

      await queryClient.invalidateQueries({ queryKey: branchesQueryKeys.all });
      queryClient.invalidateQueries({ queryKey: branchGitStatusQueryKeys.all });
    },
  });
}
