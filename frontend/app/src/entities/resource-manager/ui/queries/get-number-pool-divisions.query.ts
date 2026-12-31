import { queryOptions, useQuery } from "@tanstack/react-query";

import { DISPLAY_QUERY_STALE_TIME_MS } from "@/shared/api/query-stale-time";
import { useTimeFrameDate } from "@/shared/routing/time-frame-provider";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import {
  type GetNumberPoolDivisionsParams,
  getNumberPoolDivisions,
} from "@/entities/resource-manager/domain/use-cases/get-number-pool-divisions";
import { resourceManagerQueryKeys } from "@/entities/resource-manager/ui/queries/resource-manager.query-keys";

export function getNumberPoolDivisionsQueryOptions(params: GetNumberPoolDivisionsParams) {
  return queryOptions({
    queryKey: resourceManagerQueryKeys.numberPoolDivisions(params),
    queryFn: () => getNumberPoolDivisions(params),
    staleTime: DISPLAY_QUERY_STALE_TIME_MS,
  });
}

export function useGetNumberPoolDivisions(poolId: string) {
  const { currentBranch } = useCurrentBranch();
  const timeMachineDate = useTimeFrameDate();

  return useQuery(
    getNumberPoolDivisionsQueryOptions({
      poolId,
      branchName: currentBranch.name,
      atDate: timeMachineDate,
    })
  );
}
