import { queryOptions, useQuery } from "@tanstack/react-query";

import { LIVE_QUERY_STALE_TIME_MS } from "@/shared/api/query-stale-time";
import type { QueryConfig } from "@/shared/api/types";

import {
  type GetTaskDetailsTitleParams,
  getTaskDetailsTitle,
} from "@/entities/tasks/domain/use-cases/get-task-details-title";
import { tasksQueryKeys } from "@/entities/tasks/ui/queries/tasks.query-keys";

export function getTaskDetailsTitleQueryOptions(params: GetTaskDetailsTitleParams) {
  return queryOptions({
    queryKey: tasksQueryKeys.detailsTitle(params),
    queryFn: () => getTaskDetailsTitle(params),
    staleTime: LIVE_QUERY_STALE_TIME_MS,
  });
}

export function useGetTaskDetailsTitle(
  params: GetTaskDetailsTitleParams,
  config?: QueryConfig<typeof getTaskDetailsTitleQueryOptions>
) {
  return useQuery({
    ...getTaskDetailsTitleQueryOptions(params),
    ...config,
  });
}
