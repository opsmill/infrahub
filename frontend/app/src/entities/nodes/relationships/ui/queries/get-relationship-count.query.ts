import { queryOptions, useQuery } from "@tanstack/react-query";

import { displayQueryStaleTime } from "@/shared/api/query-stale-time";
import type { ContextParams, QueryConfig } from "@/shared/api/types";
import { useTimeFrameDate } from "@/shared/routing/time-frame-provider";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import {
  type GetRelationshipCountParams,
  getRelationshipCount,
} from "@/entities/nodes/relationships/domain/use-cases/get-relationship-count";
import { relationshipsQueryKeys } from "@/entities/nodes/relationships/ui/queries/relationships.query-keys";

export function getRelationshipCountQueryOptions(params: GetRelationshipCountParams) {
  return queryOptions({
    queryKey: relationshipsQueryKeys.count(params),
    queryFn: () => getRelationshipCount(params),
    staleTime: displayQueryStaleTime,
  });
}

export type UseGetRelationshipCountParams = Omit<GetRelationshipCountParams, keyof ContextParams>;
export type UseGetRelationshipCountOptions = QueryConfig<typeof getRelationshipCountQueryOptions>;

export function useGetRelationshipCount(
  params: UseGetRelationshipCountParams,
  config: UseGetRelationshipCountOptions = {}
) {
  const { currentBranch } = useCurrentBranch();
  const timeMachineDate = useTimeFrameDate();

  return useQuery({
    ...getRelationshipCountQueryOptions({
      ...params,
      branchName: currentBranch.name,
      atDate: timeMachineDate,
    }),
    ...config,
  });
}
