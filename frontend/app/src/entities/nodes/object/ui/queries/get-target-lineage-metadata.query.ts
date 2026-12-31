import { queryOptions, useQuery } from "@tanstack/react-query";

import { DISPLAY_QUERY_STALE_TIME_MS } from "@/shared/api/query-stale-time";
import type { ContextParams } from "@/shared/api/types";
import { useTimeFrameDate } from "@/shared/routing/time-frame-provider";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import {
  type GetTargetLineageMetadataParams,
  getTargetLineageMetadata,
} from "@/entities/nodes/object/domain/use-cases/get-target-lineage-metadata";
import { objectQueryKeys } from "@/entities/nodes/object/ui/queries/object.query-keys";

function getTargetLineageMetadataQueryOptions(params: GetTargetLineageMetadataParams) {
  return queryOptions({
    queryKey: objectQueryKeys.targetLineageMetadata(params),
    queryFn: () => getTargetLineageMetadata(params),
    staleTime: DISPLAY_QUERY_STALE_TIME_MS,
  });
}

export function useGetTargetLineageMetadata(
  params: Omit<GetTargetLineageMetadataParams, keyof ContextParams>
) {
  const { currentBranch } = useCurrentBranch();
  const timeMachineDate = useTimeFrameDate();

  return useQuery(
    getTargetLineageMetadataQueryOptions({
      ...params,
      branchName: currentBranch.name,
      atDate: timeMachineDate,
    })
  );
}
