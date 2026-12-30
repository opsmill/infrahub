import { queryOptions, useQuery } from "@tanstack/react-query";
import { useAtomValue } from "jotai";

import { DISPLAY_QUERY_STALE_TIME_MS } from "@/shared/api/query-stale-time";
import type { ContextParams, QueryConfig } from "@/shared/api/types";
import { datetimeAtom } from "@/shared/stores/time.atom";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { getMenu } from "@/entities/navigation/domain/use-cases/get-menu";

export function menuQueryOptions({ branchName, atDate }: ContextParams) {
  return queryOptions({
    queryKey: [branchName, atDate, "menu"],
    queryFn: () => getMenu({ branchName, atDate }),
    staleTime: DISPLAY_QUERY_STALE_TIME_MS,
  });
}

export function useMenu(config?: QueryConfig<typeof menuQueryOptions>) {
  const { currentBranch } = useCurrentBranch();
  const timeMachineDate = useAtomValue(datetimeAtom);

  return useQuery({
    ...menuQueryOptions({
      branchName: currentBranch.name,
      atDate: timeMachineDate,
    }),
    ...config,
  });
}
