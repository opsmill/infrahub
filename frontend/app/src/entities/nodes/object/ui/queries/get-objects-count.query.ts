import { queryOptions, useQuery } from "@tanstack/react-query";

import type { ContextParams, QueryConfig } from "@/shared/api/types";
import { useTimeFrameDate } from "@/shared/routing/time-frame-provider";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import {
  type GetObjectsCountParams,
  getObjectsCount,
} from "@/entities/nodes/object/domain/use-cases/get-objects-count";
import { objectQueryKeys } from "@/entities/nodes/object/ui/queries/object.query-keys";

export function getObjectsCountQueryOptions(params: GetObjectsCountParams) {
  return queryOptions({
    queryKey: objectQueryKeys.count(params),
    queryFn: async () => {
      return getObjectsCount(params);
    },
  });
}

export function useObjectsCount(
  params: Omit<GetObjectsCountParams, keyof ContextParams>,
  config?: Pick<QueryConfig<typeof getObjectsCountQueryOptions>, "enabled" | "staleTime">
) {
  const { currentBranch } = useCurrentBranch();
  const timeMachineDate = useTimeFrameDate();

  return useQuery({
    ...getObjectsCountQueryOptions({
      ...params,
      branchName: currentBranch.name,
      atDate: timeMachineDate,
    }),
    ...config,
  });
}
