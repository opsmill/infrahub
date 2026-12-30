import { queryOptions, useQuery } from "@tanstack/react-query";
import { useAtomValue } from "jotai";

import type { QueryConfig } from "@/shared/api/types";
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
  });
}

export function useGetNumberPool(
  poolId: string,
  config?: Pick<QueryConfig<typeof getNumberPoolQueryOptions>, "refetchOnMount">
) {
  const { currentBranch } = useCurrentBranch();
  const timeMachineDate = useAtomValue(datetimeAtom);

  return useQuery({
    ...getNumberPoolQueryOptions({
      poolId,
      branchName: currentBranch.name,
      atDate: timeMachineDate,
    }),
    ...config,
  });
}

/** The pool for a form, which is always requested again when it opens. Wait for `isFetchedAfterMount` before reading it. */
export function useGetNumberPoolForEditing(poolId: string) {
  return useGetNumberPool(poolId, { refetchOnMount: "always" });
}
