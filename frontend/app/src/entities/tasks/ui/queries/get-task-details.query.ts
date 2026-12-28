import { queryOptions, useQuery } from "@tanstack/react-query";

import { LIVE_QUERY_STALE_TIME_MS } from "@/shared/api/query-stale-time";
import type { QueryConfig } from "@/shared/api/types";

import {
  type GetTaskDetailsParams,
  getTaskDetails,
} from "@/entities/tasks/domain/use-cases/get-task-details";
import { tasksQueryKeys } from "@/entities/tasks/ui/queries/tasks.query-keys";

export function getTaskDetailsQueryOptions(params?: GetTaskDetailsParams) {
  return queryOptions({
    queryKey: tasksQueryKeys.details(params),
    queryFn: () => getTaskDetails(params),
    staleTime: LIVE_QUERY_STALE_TIME_MS,
  });
}

export function useGetTaskDetails(
  params?: GetTaskDetailsParams,
  config?: QueryConfig<typeof getTaskDetailsQueryOptions>
) {
  return useQuery({
    ...getTaskDetailsQueryOptions(params),
    ...config,
  });
}
