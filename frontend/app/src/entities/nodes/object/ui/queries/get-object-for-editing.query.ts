import { queryOptions, useQuery } from "@tanstack/react-query";
import { useAtomValue } from "jotai";

import type { ContextParams, QueryConfig } from "@/shared/api/types";
import { datetimeAtom } from "@/shared/stores/time.atom";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import {
  type GetObjectForEditingParams,
  getObjectForEditing,
} from "@/entities/nodes/object/domain/use-cases/get-object-for-editing";
import { objectItemEditQueryKeys } from "@/entities/nodes/object/ui/queries/object-item-edit.query-keys";

// A form that starts from cached values could save over a change made since they were fetched.
const OBJECT_FOR_EDITING_STALE_TIME_MS = 0;

export function getObjectForEditingQueryOptions(params: GetObjectForEditingParams) {
  const { objectKind, objectId, extraRelationshipNames, branchName, atDate } = params;

  return queryOptions({
    queryKey: objectItemEditQueryKeys.detail({
      objectKind,
      objectId,
      extraRelationshipNames,
      branchName,
      atDate,
    }),
    queryFn: () => getObjectForEditing(params),
    staleTime: OBJECT_FOR_EDITING_STALE_TIME_MS,
  });
}

export type UseGetObjectForEditingOptions = QueryConfig<typeof getObjectForEditingQueryOptions>;

export function useGetObjectForEditing(
  params: Omit<GetObjectForEditingParams, keyof ContextParams>,
  config?: UseGetObjectForEditingOptions
) {
  const { currentBranch } = useCurrentBranch();
  const timeMachineDate = useAtomValue(datetimeAtom);

  return useQuery({
    ...getObjectForEditingQueryOptions({
      ...params,
      branchName: currentBranch.name,
      atDate: timeMachineDate,
    }),
    ...config,
  });
}
