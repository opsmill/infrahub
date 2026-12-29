import { useMutation } from "@tanstack/react-query";

import { queryClient } from "@/shared/api/rest/client";
import { store } from "@/shared/stores";

import { branchGitStatusQueryKeys } from "@/entities/branch-git-status/ui/queries/branch-git-status.query-keys";
import type { AcceptedBranchDeletion } from "@/entities/branches/domain/model/branch-deletion";
import { deleteBranches } from "@/entities/branches/domain/use-cases/delete-branches";
import { useNavigateAfterBranchRemoval } from "@/entities/branches/ui/hooks/use-navigate-after-branch-removal";
import { branchesQueryKeys } from "@/entities/branches/ui/queries/branch.query-keys";
import { deletingBranchIdsState } from "@/entities/branches/ui/stores/listed-branches.atom";
import { toastDeletionFailures } from "@/entities/branches/ui/toast-deletion-failures";
import { toastDeletionResultUnknown } from "@/entities/branches/ui/toast-deletion-result-unknown";
import { toastDeletionStarted } from "@/entities/branches/ui/toast-deletion-started";
import { hasTaskFailed } from "@/entities/tasks/domain/use-cases/has-task-failed";
import { isTaskFinishedQueryOptions } from "@/entities/tasks/ui/queries/is-task-finished.query";
import { waitForTaskEnd } from "@/entities/tasks/ui/queries/wait-for-task-end";

const DELETION_TASK_FAILED =
  "The deletion started but did not finish. Open the task list for details.";

// Leaves out the details of a branch, because a failed reload would replace them with an error.
const reloadBranchLists = () =>
  Promise.all([
    queryClient.invalidateQueries({ queryKey: branchesQueryKeys.all, exact: true }),
    queryClient.invalidateQueries({ queryKey: branchesQueryKeys.lists() }),
    queryClient.invalidateQueries({ queryKey: branchesQueryKeys.counts() }),
  ]);

async function getDeletionResult(taskId: string) {
  const waitResult = await waitForTaskEnd(queryClient, taskId);
  if (waitResult !== "ended") return waitResult;

  const hasFailed = await hasTaskFailed({ taskId }).catch(() => null);
  // The end of the session clears the cache, and the next user must not view this result.
  const { queryKey } = isTaskFinishedQueryOptions({ taskId });
  if (!queryClient.getQueryState(queryKey)) return "interrupted";

  if (hasFailed === null) return "unknown";
  return hasFailed ? "failed" : "completed";
}

async function followDeletion({ id, name, taskId }: AcceptedBranchDeletion) {
  const result = taskId ? await getDeletionResult(taskId) : "completed";
  if (result === "completed") return;

  if (result === "failed") toastDeletionFailures([{ name, reason: DELETION_TASK_FAILED }]);
  if (result === "unknown") toastDeletionResultUnknown(name);

  await reloadBranchLists();
  store.set(deletingBranchIdsState, (ids) => ids.filter((deletingId) => deletingId !== id));
}

async function followDeletions(accepted: AcceptedBranchDeletion[]) {
  store.set(deletingBranchIdsState, (ids) => [...ids, ...accepted.map(({ id }) => id)]);

  await Promise.all(accepted.map(followDeletion));

  reloadBranchLists();
  queryClient.invalidateQueries({ queryKey: branchGitStatusQueryKeys.all });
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
        toastDeletionStarted(accepted);

        // Not awaited, because the task can be long.
        followDeletions(accepted);
      }

      reloadBranchLists();
    },
  });
}
