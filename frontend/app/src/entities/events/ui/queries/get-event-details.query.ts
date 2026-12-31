import { queryOptions, useQuery } from "@tanstack/react-query";

import { displayQueryStaleTime } from "@/shared/api/query-stale-time";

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
    staleTime: displayQueryStaleTime,
  });
}

export const useGetEventDetails = (params: GetEventDetailsParams) => {
  return useQuery(getEventDetailsQueryOptions(params));
};
