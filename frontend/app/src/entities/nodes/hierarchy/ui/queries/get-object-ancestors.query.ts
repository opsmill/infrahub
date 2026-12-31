import { queryOptions, useQuery } from "@tanstack/react-query";

import { displayQueryStaleTime } from "@/shared/api/query-stale-time";
import type { ContextParams, QueryConfig } from "@/shared/api/types";
import { useTimeFrameDate } from "@/shared/routing/time-frame-provider";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import {
  type GetObjectAncestorsParams,
  getObjectAncestors,
} from "@/entities/nodes/hierarchy/domain/use-cases/get-object-ancestors";
import { objectQueryKeys } from "@/entities/nodes/object/ui/queries/object.query-keys";

export function getObjectAncestorsQueryOptions(params: GetObjectAncestorsParams) {
  return queryOptions({
    queryKey: objectQueryKeys.ancestors(params),
    queryFn: () => getObjectAncestors(params),
    staleTime: displayQueryStaleTime,
  });
}

export type UseGetObjectAncestorsQueryConfig = QueryConfig<typeof getObjectAncestorsQueryOptions>;

export function useGetObjectAncestors(
  params: Omit<GetObjectAncestorsParams, keyof ContextParams>,
  config?: UseGetObjectAncestorsQueryConfig
) {
  const { currentBranch } = useCurrentBranch();
  const timeMachineDate = useTimeFrameDate();

  return useQuery({
    ...getObjectAncestorsQueryOptions({
      branchName: currentBranch.name,
      atDate: timeMachineDate,
      ...params,
    }),
    ...config,
  });
}
