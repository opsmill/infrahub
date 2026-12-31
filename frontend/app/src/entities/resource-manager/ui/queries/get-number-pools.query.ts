import { queryOptions, useQuery } from "@tanstack/react-query";

import type { ContextParams } from "@/shared/api/types";
import { useTimeFrameDate } from "@/shared/routing/time-frame-provider";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import {
  type GetNumberPoolsParams,
  getNumberPools,
} from "@/entities/resource-manager/domain/use-cases/get-number-pools";
import { resourceManagerQueryKeys } from "@/entities/resource-manager/ui/queries/resource-manager.query-keys";

export function getNumberPoolsQueryOptions(params: GetNumberPoolsParams) {
  return queryOptions({
    queryKey: resourceManagerQueryKeys.numberPools(params),
    queryFn: () => getNumberPools(params),
  });
}

export function useGetNumberPools({
  objectKinds,
}: Omit<GetNumberPoolsParams, keyof ContextParams>) {
  const { currentBranch } = useCurrentBranch();
  const timeMachineDate = useTimeFrameDate();

  return useQuery(
    getNumberPoolsQueryOptions({
      branchName: currentBranch.name,
      atDate: timeMachineDate,
      objectKinds,
    })
  );
}
