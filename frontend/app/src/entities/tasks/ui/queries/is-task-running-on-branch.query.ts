import { queryOptions } from "@tanstack/react-query";

import { markServerDataAsChanging } from "@/shared/api/query-stale-time";

import { isTaskRunningOnBranch } from "@/entities/tasks/domain/use-cases/is-task-running-on-branch";
import { tasksQueryKeys } from "@/entities/tasks/ui/queries/tasks.query-keys";

export const isTaskRunningOnBranchQueryOptions = (branch: string) => {
  return queryOptions({
    queryKey: tasksQueryKeys.isRunning(branch),
    queryFn: async () => {
      const isRunning = await isTaskRunningOnBranch(branch);
      if (isRunning) markServerDataAsChanging();
      return isRunning;
    },
  });
};
