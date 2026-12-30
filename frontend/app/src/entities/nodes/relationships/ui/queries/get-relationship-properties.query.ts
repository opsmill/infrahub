import { queryOptions, useQuery } from "@tanstack/react-query";
import { useAtomValue } from "jotai";

import { DISPLAY_QUERY_STALE_TIME_MS } from "@/shared/api/query-stale-time";
import { datetimeAtom } from "@/shared/stores/time.atom";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import {
  type GetRelationshipPropertiesParams,
  getRelationshipProperties,
} from "@/entities/nodes/relationships/domain/use-cases/get-relationship-properties";
import { relationshipsQueryKeys } from "@/entities/nodes/relationships/ui/queries/relationships.query-keys";

export type UseGetRelationshipPropertiesParams = Omit<
  GetRelationshipPropertiesParams,
  "branchName" | "atDate"
>;

export function getRelationshipPropertiesQueryOptions(params: GetRelationshipPropertiesParams) {
  return queryOptions({
    queryKey: relationshipsQueryKeys.properties({
      ...params,
      objectKind: params.parentKind,
      objectId: params.parentId,
    }),
    queryFn: () => getRelationshipProperties(params),
    staleTime: DISPLAY_QUERY_STALE_TIME_MS,
  });
}

export function useGetRelationshipProperties(params: UseGetRelationshipPropertiesParams) {
  const { currentBranch } = useCurrentBranch();
  const timeMachineDate = useAtomValue(datetimeAtom);

  return useQuery(
    getRelationshipPropertiesQueryOptions({
      ...params,
      branchName: currentBranch.name,
      atDate: timeMachineDate,
    })
  );
}
