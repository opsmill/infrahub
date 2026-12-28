import { infiniteQueryOptions, useInfiniteQuery } from "@tanstack/react-query";

import { LIVE_QUERY_STALE_TIME_MS } from "@/shared/api/query-stale-time";
import type { PaginationParams } from "@/shared/api/types";
import { DEFAULT_PAGE_SIZE } from "@/shared/utils/pagination";

import {
  type GetTaskListParams,
  getTaskList,
} from "@/entities/tasks/domain/use-cases/get-task-list";
import { tasksQueryKeys } from "@/entities/tasks/ui/queries/tasks.query-keys";

type GetTaskListInfiniteQueryParams = Omit<GetTaskListParams, keyof PaginationParams>;

export function getTaskListInfiniteQueryOptions(params: GetTaskListInfiniteQueryParams) {
  return infiniteQueryOptions({
    queryKey: tasksQueryKeys.list(params),
    staleTime: LIVE_QUERY_STALE_TIME_MS,
    queryFn: ({ pageParam }) =>
      getTaskList(
        { ...params, offset: pageParam, limit: DEFAULT_PAGE_SIZE },
        { silenceErrors: true }
      ),
    initialPageParam: 0,
    getNextPageParam: (lastPage, _, lastPageParam) =>
      lastPage.length < DEFAULT_PAGE_SIZE ? undefined : lastPageParam + DEFAULT_PAGE_SIZE,
  });
}

export function useGetTaskList(params: GetTaskListInfiniteQueryParams) {
  return useInfiniteQuery(getTaskListInfiniteQueryOptions(params));
}
