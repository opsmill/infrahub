import { queryOptions, useQuery } from "@tanstack/react-query";

import { DISPLAY_QUERY_STALE_TIME_MS } from "@/shared/api/query-stale-time";
import type { QueryConfig } from "@/shared/api/types";

import {
  type GetArtifactsDiffParams,
  getArtifactsDiff,
} from "@/entities/diff/domain/use-cases/get-artifacts-diff";
import { artifactsDiffKeys } from "@/entities/diff/ui/queries/diff.query-keys";

export function getArtifactsDiffQueryOptions({ branch }: GetArtifactsDiffParams) {
  return queryOptions({
    queryKey: artifactsDiffKeys.list(branch),
    queryFn: () => getArtifactsDiff({ branch }),
    staleTime: DISPLAY_QUERY_STALE_TIME_MS,
  });
}

export function useGetArtifactsDiff(
  params: GetArtifactsDiffParams,
  config?: QueryConfig<typeof getArtifactsDiffQueryOptions>
) {
  return useQuery({ ...getArtifactsDiffQueryOptions(params), ...config });
}
