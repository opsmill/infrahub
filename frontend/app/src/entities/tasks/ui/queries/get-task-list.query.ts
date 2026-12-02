import { queryOptions, useQuery } from "@tanstack/react-query";

import type { QueryConfig } from "@/shared/api/types";
import usePagination from "@/shared/hooks/usePagination";

import {
  type GetTaskListParams,
  getTaskList,
} from "@/entities/tasks/domain/use-cases/get-task-list";
import { tasksQueryKeys } from "@/entities/tasks/ui/queries/tasks.query-keys";

// Background workers change the state of a task, so no mutation can refresh this list at the right time.
const TASK_LIST_STALE_TIME_MS = 0;

export function getTaskListQueryOptions(params: GetTaskListParams) {
  return queryOptions({
    queryKey: tasksQueryKeys.list(params),
    queryFn: () => getTaskList(params),
    staleTime: TASK_LIST_STALE_TIME_MS,
  });
}

export function useGetTaskList(
  params?: GetTaskListParams,
  config?: QueryConfig<typeof getTaskListQueryOptions>
) {
  const [{ offset, limit }] = usePagination();

  return useQuery({
    ...getTaskListQueryOptions({ ...params, offset, limit }),
    ...config,
  });
}
