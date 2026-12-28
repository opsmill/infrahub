import { useMutation } from "@tanstack/react-query";

import { queryClient } from "@/shared/api/rest/client";
import { store } from "@/shared/stores";

import { branchGitStatusQueryKeys } from "@/entities/branch-git-status/ui/queries/branch-git-status.query-keys";
import type { AcceptedBranchDeletion } from "@/entities/branches/domain/model/branch-deletion";
import { deleteBranches } from "@/entities/branches/domain/use-cases/delete-branches";
import { deletingBranchNamesState } from "@/entities/branches/stores";
import { useNavigateAfterBranchRemoval } from "@/entities/branches/ui/hooks/use-navigate-after-branch-removal";
import { branchesQueryKeys } from "@/entities/branches/ui/queries/branch.query-keys";
import { toastDeletionFailures } from "@/entities/branches/ui/toast-deletion-failures";
import { toastDeletionResultUnknown } from "@/entities/branches/ui/toast-deletion-result-unknown";
import { toastDeletionStarted } from "@/entities/branches/ui/toast-deletion-started";
import { hasTaskFailed } from "@/entities/tasks/domain/use-cases/has-task-failed";
import { waitForTaskEnd } from "@/entities/tasks/ui/queries/wait-for-task-end";

const DELETION_TASK_FAILED =
  "The deletion started but did not finish. Open the task list for details.";

async function reportDeletionResult({ name, taskId }: AcceptedBranchDeletion) {
  if (!taskId) return;

  const waitResult = await waitForTaskEnd(queryClient, taskId);
  if (waitResult === "interrupted") return;

  const hasFailed =
    waitResult === "ended" ? await hasTaskFailed({ taskId }).catch(() => null) : null;
  if (hasFailed === null) toastDeletionResultUnknown(name);
  if (hasFailed) toastDeletionFailures([{ name, reason: DELETION_TASK_FAILED }]);
}

async function followDeletions(accepted: AcceptedBranchDeletion[]) {
  await Promise.all(accepted.map(reportDeletionResult));

  queryClient.invalidateQueries({ queryKey: branchGitStatusQueryKeys.all });
  // A list that is not on screen is not reloaded, so it would show the deleted branches when it opens again.
  queryClient.removeQueries({ queryKey: branchesQueryKeys.lists(), type: "inactive" });
  await queryClient.invalidateQueries({ queryKey: branchesQueryKeys.all });

  const names = accepted.map(({ name }) => name);
  store.set(deletingBranchNamesState, (prev) => prev.filter((name) => !names.includes(name)));
}

export function useDeleteBranchesMutation() {
  const { leaveDeletedBranch } = useNavigateAfterBranchRemoval();

  return useMutation({
    mutationFn: deleteBranches,
    onSuccess: async ({ accepted, refused }) => {
      toastDeletionFailures(refused);

      if (accepted.length > 0) {
        // A URL that still names the branch once the lists drop it is reported to the user as an error.
        for (const { name } of accepted) await leaveDeletedBranch(name);
        store.set(deletingBranchNamesState, (prev) => [
          ...prev,
          ...accepted.map(({ name }) => name),
        ]);
        toastDeletionStarted(accepted);

        // Not awaited, because the task can be long.
        followDeletions(accepted);
      }

      queryClient.invalidateQueries({ queryKey: branchesQueryKeys.all });
    },
  });
}
