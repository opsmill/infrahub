import { queryOptions, useQuery } from "@tanstack/react-query";
import { useAtomValue } from "jotai";

import { LIVE_QUERY_STALE_TIME_MS } from "@/shared/api/query-stale-time";
import { datetimeAtom } from "@/shared/stores/time.atom";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import {
  type GetNumberPoolParams,
  getNumberPool,
} from "@/entities/resource-manager/domain/use-cases/get-number-pool";
import { resourceManagerQueryKeys } from "@/entities/resource-manager/ui/queries/resource-manager.query-keys";

export function getNumberPoolQueryOptions(params: GetNumberPoolParams) {
  return queryOptions({
    queryKey: resourceManagerQueryKeys.numberPool(params),
    queryFn: () => getNumberPool(params),
    // A form that starts from older values could save over a change made since they were fetched.
    staleTime: LIVE_QUERY_STALE_TIME_MS,
  });
}

export function useGetNumberPool(poolId: string) {
  const { currentBranch } = useCurrentBranch();
  const timeMachineDate = useAtomValue(datetimeAtom);

  return useQuery(
    getNumberPoolQueryOptions({
      poolId,
      branchName: currentBranch.name,
      atDate: timeMachineDate,
    })
  );
}
