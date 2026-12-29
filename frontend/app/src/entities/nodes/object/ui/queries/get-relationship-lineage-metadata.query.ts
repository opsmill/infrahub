import { queryOptions, useQuery } from "@tanstack/react-query";
import { useAtomValue } from "jotai";

import type { ContextParams, QueryConfig } from "@/shared/api/types";
import { datetimeAtom } from "@/shared/stores/time.atom";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import {
  type GetRelationshipLineageMetadataParams,
  getRelationshipLineageMetadata,
} from "@/entities/nodes/object/domain/use-cases/get-relationship-lineage-metadata";
import { objectQueryKeys } from "@/entities/nodes/object/ui/queries/object.query-keys";

export function getRelationshipLineageMetadataQueryOptions(
  params: GetRelationshipLineageMetadataParams
) {
  return queryOptions({
    queryKey: objectQueryKeys.relationshipLineageMetadata(params),
    queryFn: () => getRelationshipLineageMetadata(params),
  });
}

export function useGetRelationshipLineageMetadata(
  params: Omit<GetRelationshipLineageMetadataParams, keyof ContextParams>,
  config: QueryConfig<typeof getRelationshipLineageMetadataQueryOptions> = {}
) {
  const { currentBranch } = useCurrentBranch();
  const timeMachineDate = useAtomValue(datetimeAtom);

  return useQuery({
    ...getRelationshipLineageMetadataQueryOptions({
      ...params,
      branchName: currentBranch.name,
      atDate: timeMachineDate,
    }),
    ...config,
  });
}
