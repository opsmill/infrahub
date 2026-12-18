import { queryOptions, useQuery } from "@tanstack/react-query";
import { useAtomValue } from "jotai";

import type { ContextParams, QueryConfig } from "@/shared/api/types";
import { datetimeAtom } from "@/shared/stores/time.atom";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import {
  type GetRelationshipLineageParams,
  getRelationshipLineage,
} from "@/entities/nodes/object/domain/use-cases/get-relationship-lineage";
import { objectQueryKeys } from "@/entities/nodes/object/ui/queries/object.query-keys";

export function getRelationshipLineageQueryOptions(params: GetRelationshipLineageParams) {
  return queryOptions({
    queryKey: objectQueryKeys.relationshipLineage(params),
    queryFn: () => getRelationshipLineage(params),
  });
}

export function useGetRelationshipLineage(
  params: Omit<GetRelationshipLineageParams, keyof ContextParams>,
  config: QueryConfig<typeof getRelationshipLineageQueryOptions> = {}
) {
  const { currentBranch } = useCurrentBranch();
  const timeMachineDate = useAtomValue(datetimeAtom);

  return useQuery({
    ...getRelationshipLineageQueryOptions({
      ...params,
      branchName: currentBranch.name,
      atDate: timeMachineDate,
    }),
    ...config,
  });
}
