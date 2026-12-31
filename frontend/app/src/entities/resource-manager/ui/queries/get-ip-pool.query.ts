import { queryOptions, useQuery } from "@tanstack/react-query";

import { DISPLAY_QUERY_STALE_TIME_MS } from "@/shared/api/query-stale-time";
import { useTimeFrameDate } from "@/shared/routing/time-frame-provider";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import {
  type GetIpPoolParams,
  getIpPool,
} from "@/entities/resource-manager/domain/use-cases/get-ip-pool";
import { resourceManagerQueryKeys } from "@/entities/resource-manager/ui/queries/resource-manager.query-keys";

export function getIpPoolQueryOptions(params: GetIpPoolParams) {
  return queryOptions({
    queryKey: resourceManagerQueryKeys.ipPool(params),
    queryFn: () => getIpPool(params),
    staleTime: DISPLAY_QUERY_STALE_TIME_MS,
  });
}

export type UseGetIpPoolParams = Pick<GetIpPoolParams, "poolId" | "poolKind">;

export function useGetIpPool({ poolId, poolKind }: UseGetIpPoolParams) {
  const { currentBranch } = useCurrentBranch();
  const timeMachineDate = useTimeFrameDate();

  return useQuery(
    getIpPoolQueryOptions({
      poolId,
      poolKind,
      branchName: currentBranch.name,
      atDate: timeMachineDate,
    })
  );
}
