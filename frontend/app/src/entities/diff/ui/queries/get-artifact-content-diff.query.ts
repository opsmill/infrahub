import { queryOptions, useQuery } from "@tanstack/react-query";

import { LIVE_QUERY_STALE_TIME_MS } from "@/shared/api/query-stale-time";
import type { QueryConfig } from "@/shared/api/types";

import {
  type GetArtifactContentDiffParams,
  getArtifactContentDiff,
} from "@/entities/diff/domain/use-cases/get-artifact-content-diff";
import { artifactContentDiffKeys } from "@/entities/diff/ui/queries/diff.query-keys";

export function getArtifactContentDiffQueryOptions(params: GetArtifactContentDiffParams) {
  return queryOptions({
    queryKey: artifactContentDiffKeys.detail(params),
    queryFn: () => getArtifactContentDiff(params),
    staleTime: LIVE_QUERY_STALE_TIME_MS,
  });
}

export function useGetArtifactContentDiff(
  params: GetArtifactContentDiffParams,
  config?: QueryConfig<typeof getArtifactContentDiffQueryOptions>
) {
  return useQuery({ ...getArtifactContentDiffQueryOptions(params), ...config });
}
