import { queryOptions, useQuery } from "@tanstack/react-query";
import { useAtomValue } from "jotai";

import { DISPLAY_QUERY_STALE_TIME_MS } from "@/shared/api/query-stale-time";
import { useTimeFrameDate } from "@/shared/routing/time-frame-provider";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { getWeightedPrefixKinds } from "@/entities/resource-manager/domain/rules/get-weighted-prefix-kinds";
import {
  type GetIpPoolUtilizationParams,
  getIpPoolUtilization,
} from "@/entities/resource-manager/domain/use-cases/get-ip-pool-utilization";
import { resourceManagerQueryKeys } from "@/entities/resource-manager/ui/queries/resource-manager.query-keys";
import { nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";

export function getIpPoolUtilizationQueryOptions(params: GetIpPoolUtilizationParams) {
  return queryOptions({
    queryKey: resourceManagerQueryKeys.ipPoolUtilization(params),
    queryFn: () => getIpPoolUtilization(params),
    staleTime: DISPLAY_QUERY_STALE_TIME_MS,
  });
}

export interface UseGetIpPoolUtilizationOptions {
  refetchOnMount?: boolean;
}

export function useGetIpPoolUtilization(
  poolId: string,
  { refetchOnMount }: UseGetIpPoolUtilizationOptions = {}
) {
  const { currentBranch } = useCurrentBranch();
  const timeMachineDate = useTimeFrameDate();
  const nodeSchemas = useAtomValue(nodeSchemasAtom);

  return useQuery({
    ...getIpPoolUtilizationQueryOptions({
      poolId,
      weightedKinds: getWeightedPrefixKinds(nodeSchemas),
      branchName: currentBranch.name,
      atDate: timeMachineDate,
    }),
    refetchOnMount,
  });
}
