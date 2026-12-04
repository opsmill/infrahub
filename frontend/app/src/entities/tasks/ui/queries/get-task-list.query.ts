import { infiniteQueryOptions, useInfiniteQuery } from "@tanstack/react-query";

import type { PaginationParams } from "@/shared/api/types";
import { DEFAULT_PAGE_SIZE } from "@/shared/utils/pagination";

import {
  type GetTaskListParams,
  getTaskList,
} from "@/entities/tasks/domain/use-cases/get-task-list";
import { tasksQueryKeys } from "@/entities/tasks/ui/queries/tasks.query-keys";

type GetTaskListPagesParams = Omit<GetTaskListParams, keyof PaginationParams>;

export function getTaskListInfiniteQueryOptions(params: GetTaskListPagesParams = {}) {
  return infiniteQueryOptions({
    queryKey: tasksQueryKeys.list(params),
    queryFn: ({ pageParam }) =>
      getTaskList({ ...params, offset: pageParam, limit: DEFAULT_PAGE_SIZE }),
    initialPageParam: 0,
    getNextPageParam: (lastPage, _, lastPageParam) =>
      lastPage.length < DEFAULT_PAGE_SIZE ? undefined : lastPageParam + DEFAULT_PAGE_SIZE,
  });
}

export function useGetTaskList(params: GetTaskListPagesParams = {}) {
  return useInfiniteQuery(getTaskListInfiniteQueryOptions(params));
}
