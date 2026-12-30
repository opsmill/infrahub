import { queryOptions, useQuery } from "@tanstack/react-query";

import { DISPLAY_QUERY_STALE_TIME_MS } from "@/shared/api/query-stale-time";

import {
  type GetEventDetailsParams,
  getEventDetails,
} from "@/entities/events/domain/use-cases/get-event-details";

export function getEventDetailsQueryOptions({ id }: GetEventDetailsParams) {
  return queryOptions({
    queryKey: ["events", id],
    queryFn: () => {
      return getEventDetails({ id });
    },
    staleTime: DISPLAY_QUERY_STALE_TIME_MS,
  });
}

export const useGetEventDetails = (params: GetEventDetailsParams) => {
  return useQuery(getEventDetailsQueryOptions(params));
};
