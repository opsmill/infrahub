import { queryOptions, useQuery } from "@tanstack/react-query";

import { displayQueryStaleTime } from "@/shared/api/query-stale-time";
import type { ContextParams, QueryConfig } from "@/shared/api/types";
import { useTimeFrameDate } from "@/shared/routing/time-frame-provider";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { getMenu } from "@/entities/navigation/domain/use-cases/get-menu";

export function menuQueryOptions({ branchName, atDate }: ContextParams) {
  return queryOptions({
    queryKey: [branchName, atDate, "menu"],
    queryFn: () => getMenu({ branchName, atDate }),
    staleTime: displayQueryStaleTime,
  });
}

export function useMenu(config?: QueryConfig<typeof menuQueryOptions>) {
  const { currentBranch } = useCurrentBranch();
  const timeMachineDate = useTimeFrameDate();

  return useQuery({
    ...menuQueryOptions({
      branchName: currentBranch.name,
      atDate: timeMachineDate,
    }),
    ...config,
  });
}
