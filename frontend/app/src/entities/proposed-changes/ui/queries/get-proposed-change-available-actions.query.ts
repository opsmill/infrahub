import { queryOptions, useQuery } from "@tanstack/react-query";

import { LIVE_QUERY_STALE_TIME_MS } from "@/shared/api/query-stale-time";
import type { QueryConfig } from "@/shared/api/types";

import {
  type GetProposedChangeAvailableActionsParams,
  getProposedChangeAvailableActions,
} from "@/entities/proposed-changes/domain/use-cases/get-proposed-change-available-actions";
import { proposedChangesQueryKeys } from "@/entities/proposed-changes/ui/queries/proposed-changes.query-keys";

export type GetProposedChangeAvailableActionsQueryOptionsParams =
  GetProposedChangeAvailableActionsParams;

export function getProposedChangeAvailableActionsQueryOptions({
  proposedChangeId,
}: GetProposedChangeAvailableActionsQueryOptionsParams) {
  return queryOptions({
    queryKey: proposedChangesQueryKeys.actions(proposedChangeId),
    queryFn: () => {
      return getProposedChangeAvailableActions({ proposedChangeId });
    },
    staleTime: LIVE_QUERY_STALE_TIME_MS,
  });
}

export function useGetProposedChangeAvailableActions(
  params: GetProposedChangeAvailableActionsQueryOptionsParams,
  config?: QueryConfig<typeof getProposedChangeAvailableActionsQueryOptions>
) {
  return useQuery({ ...getProposedChangeAvailableActionsQueryOptions(params), ...config });
}
