import { queryOptions, useQuery } from "@tanstack/react-query";

import { LIVE_QUERY_STALE_TIME_MS } from "@/shared/api/query-stale-time";

import {
  type GetProposedChangeDetailsParams,
  getProposedChangeDetails,
} from "@/entities/proposed-changes/domain/use-cases/get-proposed-change-details";
import { proposedChangesQueryKeys } from "@/entities/proposed-changes/ui/queries/proposed-changes.query-keys";

type GetProposedChangeDetailsQueryOptionsParams = GetProposedChangeDetailsParams;

export function getProposedChangeDetailsQueryOptions({
  proposedChangeId,
}: GetProposedChangeDetailsQueryOptionsParams) {
  return queryOptions({
    queryKey: proposedChangesQueryKeys.detail(proposedChangeId),
    queryFn: () => {
      return getProposedChangeDetails({ proposedChangeId });
    },
    staleTime: LIVE_QUERY_STALE_TIME_MS,
  });
}

export function useGetProposedChangeDetails(params: GetProposedChangeDetailsQueryOptionsParams) {
  return useQuery(getProposedChangeDetailsQueryOptions(params));
}

/** The details for a form, which are always requested again when it opens. Wait for `isFetchedAfterMount` before reading them. */
export function useGetProposedChangeDetailsForEditing(
  params: GetProposedChangeDetailsQueryOptionsParams
) {
  return useQuery({ ...getProposedChangeDetailsQueryOptions(params), refetchOnMount: "always" });
}
