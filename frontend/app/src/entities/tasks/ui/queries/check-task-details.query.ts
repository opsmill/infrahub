import { queryOptions, useQuery } from "@tanstack/react-query";

import { LIVE_QUERY_STALE_TIME_MS } from "@/shared/api/query-stale-time";
import type { QueryConfig } from "@/shared/api/types";

import {
  type CheckTaskDetailsParams,
  checkTaskDetails,
} from "@/entities/tasks/domain/use-cases/check-task-details";
import { tasksQueryKeys } from "@/entities/tasks/ui/queries/tasks.query-keys";

export function checkTaskDetailsQueryOptions(params: CheckTaskDetailsParams) {
  return queryOptions({
    queryKey: tasksQueryKeys.check(params),
    queryFn: () => checkTaskDetails(params),
    staleTime: LIVE_QUERY_STALE_TIME_MS,
  });
}

export type UseCheckTaskDetailsOptions = QueryConfig<typeof checkTaskDetailsQueryOptions>;

export function useCheckTaskDetails(
  params: CheckTaskDetailsParams,
  config?: UseCheckTaskDetailsOptions
) {
  return useQuery({
    ...checkTaskDetailsQueryOptions(params),
    ...config,
  });
}
