import { useMutation } from "@tanstack/react-query";

import { queryClient } from "@/shared/api/rest/client";
import { store } from "@/shared/stores";

import { branchGitStatusQueryKeys } from "@/entities/branch-git-status/ui/queries/branch-git-status.query-keys";
import type { AcceptedBranchDeletion } from "@/entities/branches/domain/model/branch-deletion";
import { deleteBranches } from "@/entities/branches/domain/use-cases/delete-branches";
import { branchesState } from "@/entities/branches/stores";
import { useNavigateAfterBranchRemoval } from "@/entities/branches/ui/hooks/use-navigate-after-branch-removal";
import { branchesQueryKeys } from "@/entities/branches/ui/queries/branch.query-keys";
import { getBranchesInfiniteQueryOptions } from "@/entities/branches/ui/queries/get-branches.query";
import { toastDeletionFailures } from "@/entities/branches/ui/toast-deletion-failures";
import { hasTaskFailed } from "@/entities/tasks/domain/use-cases/has-task-failed";
import { waitForTaskEnd } from "@/entities/tasks/ui/queries/wait-for-task-end";

const DELETION_TASK_FAILED =
  "The deletion started but did not finish. Open the task list for details.";

function removeBranchesFromCache(names: string[]) {
  store.set(branchesState, (prev) => prev.filter((branch) => !names.includes(branch.name)));

  queryClient.setQueryData(getBranchesInfiniteQueryOptions().queryKey, (oldData) => {
    if (!oldData) return oldData;

    return {
      ...oldData,
      pages: oldData.pages.map((page) => page.filter((branch) => !names.includes(branch.name))),
    };
  });
}

async function reloadBranchesOnceDeleted({ name, taskId }: AcceptedBranchDeletion) {
  if (taskId) {
    await waitForTaskEnd(queryClient, taskId);
    const hasFailed = await hasTaskFailed({ taskId }).catch(() => false);
    if (hasFailed) toastDeletionFailures([{ name, reason: DELETION_TASK_FAILED }]);
  }

  queryClient.invalidateQueries({ queryKey: branchesQueryKeys.all });
  queryClient.invalidateQueries({ queryKey: branchGitStatusQueryKeys.all });
}

export function useDeleteBranchesMutation() {
  const { leaveDeletedBranch } = useNavigateAfterBranchRemoval();

  return useMutation({
    mutationFn: deleteBranches,
    onSuccess: async ({ accepted, refused }) => {
      toastDeletionFailures(refused);

      if (accepted.length === 0) {
        queryClient.invalidateQueries({ queryKey: branchesQueryKeys.all });
        return;
      }

      // A URL that still names the branch once the list drops it is reported to the user as an error.
      for (const { name } of accepted) await leaveDeletedBranch(name);
      removeBranchesFromCache(accepted.map(({ name }) => name));

      // Not awaited: the server can still list the branch until its task starts, and the task can be long.
      for (const deletion of accepted) reloadBranchesOnceDeleted(deletion);
    },
  });
}
