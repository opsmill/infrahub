import { queryOptions, useQuery } from "@tanstack/react-query";

import { LIVE_QUERY_STALE_TIME_MS } from "@/shared/api/query-stale-time";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import {
  type GetTasksHomepageParams,
  getTasksHomepage,
} from "@/entities/tasks/domain/use-cases/get-tasks-homepage";
import { tasksQueryKeys } from "@/entities/tasks/ui/queries/tasks.query-keys";

export function getTasksHomepageQueryOptions(params: GetTasksHomepageParams) {
  return queryOptions({
    queryKey: tasksQueryKeys.homepage(params),
    queryFn: () => getTasksHomepage(params),
    staleTime: LIVE_QUERY_STALE_TIME_MS,
  });
}

export function useGetTasksHomepage(params: Omit<GetTasksHomepageParams, "branchName">) {
  const { currentBranch } = useCurrentBranch();

  return useQuery({
    ...getTasksHomepageQueryOptions({ ...params, branchName: currentBranch.name }),
  });
}
