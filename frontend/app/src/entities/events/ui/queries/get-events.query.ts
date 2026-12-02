import { infiniteQueryOptions, useInfiniteQuery } from "@tanstack/react-query";

import type { InfiniteQueryConfig } from "@/shared/api/types";
import { DEFAULT_PAGE_SIZE } from "@/shared/utils/pagination";

import { type GetEventsParams, getEvents } from "@/entities/events/domain/use-cases/get-events";

interface GetEventsQueryOptions extends GetEventsParams {}

// The server stores the events of a write after it has answered, so no mutation can refresh this list at the right time.
const EVENTS_STALE_TIME_MS = 0;

export function getEventsQueryOptions(filters: GetEventsParams) {
  return infiniteQueryOptions({
    queryKey: ["events", filters],
    staleTime: EVENTS_STALE_TIME_MS,
    queryFn: ({ pageParam }) =>
      getEvents({
        ...filters,
        offset: pageParam,
      }),
    initialPageParam: 0,
    getNextPageParam: (lastPage, _, lastPageParam) => {
      if (lastPage.length < DEFAULT_PAGE_SIZE) {
        return;
      }
      return lastPageParam + DEFAULT_PAGE_SIZE;
    },
  });
}

export function useGetEvents(
  filters: GetEventsQueryOptions,
  config?: InfiniteQueryConfig<typeof getEventsQueryOptions>
) {
  return useInfiniteQuery({
    ...getEventsQueryOptions(filters),
    ...config,
  });
}
