import { queryOptions, useQuery } from "@tanstack/react-query";

import type { ContextParams } from "@/shared/api/types";
import { useTimeFrameDate } from "@/shared/routing/time-frame-provider";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { type GetGroupsParams, getGroups } from "@/entities/groups/domain/use-cases/get-groups";
import { groupsQueryKeys } from "@/entities/groups/ui/queries/groups.query-keys";

export function getGroupsQueryOptions(params: GetGroupsParams) {
  return queryOptions({
    queryKey: groupsQueryKeys.list(params),
    queryFn: () => getGroups(params),
  });
}

export function useGetGroups({ objectKind, objectId }: Omit<GetGroupsParams, keyof ContextParams>) {
  const { currentBranch } = useCurrentBranch();
  const timeMachineDate = useTimeFrameDate();

  return useQuery(
    getGroupsQueryOptions({
      objectKind,
      objectId,
      branchName: currentBranch.name,
      atDate: timeMachineDate,
    })
  );
}
