import { useMutation, useQueryClient } from "@tanstack/react-query";

import { branchGitStatusQueryKeys } from "@/entities/branch-git-status/ui/queries/branch-git-status.query-keys";
import { rebaseBranch } from "@/entities/branches/domain/use-cases/rebase-branch";
import { branchesQueryKeys } from "@/entities/branches/ui/queries/branch.query-keys";
import { invalidateQueriesExceptSchemaLoad } from "@/entities/schema/ui/queries/invalidate-queries-except-schema-load";
import { tasksQueryKeys } from "@/entities/tasks/ui/queries/tasks.query-keys";

export const useRebaseBranch = () => {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: rebaseBranch,
    onSuccess: ({ relatedTaskId }) => {
      if (relatedTaskId === null) {
        // Without a background task the rebase has ended, and it can change any query read from the branch.
        invalidateQueriesExceptSchemaLoad(queryClient);
        return;
      }

      // The rebase runs as a background task, so this refresh shows only its start.
      queryClient.invalidateQueries({ queryKey: branchesQueryKeys.all });
      queryClient.invalidateQueries({ queryKey: tasksQueryKeys.all });
      queryClient.invalidateQueries({ queryKey: branchGitStatusQueryKeys.all });
    },
  });
};
