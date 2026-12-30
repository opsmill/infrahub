import { queryOptions, useQuery } from "@tanstack/react-query";

import { DISPLAY_QUERY_STALE_TIME_MS } from "@/shared/api/query-stale-time";

import {
  type GetProposedChangesCountsParams,
  getProposedChangesCounts,
} from "@/entities/proposed-changes/domain/use-cases/get-proposed-changes-counts";
import { proposedChangesQueryKeys } from "@/entities/proposed-changes/ui/queries/proposed-changes.query-keys";

type GetProposedChangesCountsQueryOptionsParams = GetProposedChangesCountsParams;

export function getProposedChangesCountsQueryOptions(
  params: GetProposedChangesCountsQueryOptionsParams
) {
  return queryOptions({
    queryKey: proposedChangesQueryKeys.count(params),
    queryFn: () => {
      return getProposedChangesCounts(params);
    },
    staleTime: DISPLAY_QUERY_STALE_TIME_MS,
  });
}

export function useGetProposedChangesCounts(params: GetProposedChangesCountsQueryOptionsParams) {
  return useQuery(getProposedChangesCountsQueryOptions(params));
}
