import { queryOptions, useQuery } from "@tanstack/react-query";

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
  });
}

export const useGetEventDetails = (params: GetEventDetailsParams) => {
  return useQuery(getEventDetailsQueryOptions(params));
};
