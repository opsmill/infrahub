import { useMutation, useQueryClient } from "@tanstack/react-query";

import { branchGitStatusQueryKeys } from "@/entities/branch-git-status/ui/queries/branch-git-status.query-keys";
import {
  type MergeBranchParams,
  mergeBranch,
} from "@/entities/branches/domain/use-cases/merge-branch";
import { branchesQueryKeys } from "@/entities/branches/ui/queries/branch.query-keys";
import { isCurrentBranchAction } from "@/entities/branches/ui/queries/is-current-branch-action";
import { refreshQueriesAfterTask } from "@/entities/branches/ui/queries/refresh-queries-after-task";
import { toastMergeProblem } from "@/entities/branches/ui/toast-merge-problem";
import { tasksQueryKeys } from "@/entities/tasks/ui/queries/tasks.query-keys";
import { waitForTaskResult } from "@/entities/tasks/ui/queries/wait-for-task-end";

export function useMergeBranch() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async (params: MergeBranchParams) => {
      const result = await mergeBranch(params);
      if (!result.ok) throw new Error("The server did not accept the branch merge.");
      return result;
    },
    onSuccess: ({ taskId }, params) => {
      if (!isCurrentBranchAction(queryClient, params)) return;
      const { branchName } = params;
      queryClient.invalidateQueries({ queryKey: branchesQueryKeys.all });
      queryClient.invalidateQueries({ queryKey: branchGitStatusQueryKeys.all });
      queryClient.invalidateQueries({ queryKey: tasksQueryKeys.all });
      if (!taskId) return;

      // The merge can finish after the user leaves both the detail page and the list.
      waitForTaskResult(queryClient, taskId).then((result) => {
        if (result === "interrupted") return;
        if (result === "failed" || result === "unknown") toastMergeProblem(branchName, result);
        refreshQueriesAfterTask(queryClient, taskId);
      });
    },
  });
}
