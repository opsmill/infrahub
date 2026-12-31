import { queryOptions, useQuery } from "@tanstack/react-query";

import { DISPLAY_QUERY_STALE_TIME_MS } from "@/shared/api/query-stale-time";
import { useTimeFrameDate } from "@/shared/routing/time-frame-provider";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import type {
  NumberPoolAllocationFilters,
  NumberPoolDivisionSelector,
} from "@/entities/resource-manager/domain/model/number-pool";
import {
  type GetNumberPoolAllocationCountParams,
  getNumberPoolAllocationCount,
} from "@/entities/resource-manager/domain/use-cases/get-number-pool-allocation-count";
import { resourceManagerQueryKeys } from "@/entities/resource-manager/ui/queries/resource-manager.query-keys";

export function getNumberPoolAllocationCountQueryOptions(
  params: GetNumberPoolAllocationCountParams
) {
  return queryOptions({
    queryKey: resourceManagerQueryKeys.numberPoolAllocationCount(params),
    queryFn: () => getNumberPoolAllocationCount(params),
    staleTime: DISPLAY_QUERY_STALE_TIME_MS,
  });
}

export interface UseGetNumberPoolAllocationCountParams {
  poolId: string;
  rangeId?: string;
  division?: NumberPoolDivisionSelector;
  filters?: NumberPoolAllocationFilters;
}

export function useGetNumberPoolAllocationCount({
  poolId,
  rangeId,
  division,
  filters,
}: UseGetNumberPoolAllocationCountParams) {
  const { currentBranch } = useCurrentBranch();
  const timeMachineDate = useTimeFrameDate();

  return useQuery(
    getNumberPoolAllocationCountQueryOptions({
      poolId,
      rangeId,
      division,
      ...filters,
      branchName: currentBranch.name,
      atDate: timeMachineDate,
    })
  );
}
