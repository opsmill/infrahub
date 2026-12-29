import { queryOptions } from "@tanstack/react-query";

import { LIVE_QUERY_STALE_TIME_MS } from "@/shared/api/query-stale-time";

import { isTaskRunningOnBranch } from "@/entities/tasks/domain/use-cases/is-task-running-on-branch";
import { tasksQueryKeys } from "@/entities/tasks/ui/queries/tasks.query-keys";

export const isTaskRunningOnBranchQueryOptions = (branch: string) => {
  return queryOptions({
    queryKey: tasksQueryKeys.isRunning(branch),
    queryFn: () => isTaskRunningOnBranch(branch),
    staleTime: LIVE_QUERY_STALE_TIME_MS,
  });
};
