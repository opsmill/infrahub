import { queryOptions, useQuery } from "@tanstack/react-query";

import { DISPLAY_QUERY_STALE_TIME_MS } from "@/shared/api/query-stale-time";
import type { QueryConfig } from "@/shared/api/types";

import {
  type GetArtifactFileParams,
  getArtifactFile,
} from "@/entities/artifacts/domain/use-cases/get-artifact-file";
import { artifactsQueryKeys } from "@/entities/artifacts/ui/queries/artifacts.query-keys";

export function getArtifactFileQueryOptions({ storageId, contentType }: GetArtifactFileParams) {
  return queryOptions({
    queryKey: artifactsQueryKeys.file(storageId, contentType),
    queryFn: () => getArtifactFile({ storageId, contentType }),
    staleTime: DISPLAY_QUERY_STALE_TIME_MS,
  });
}

export function useGetArtifactFile(
  params: GetArtifactFileParams,
  config?: QueryConfig<typeof getArtifactFileQueryOptions>
) {
  return useQuery({ ...getArtifactFileQueryOptions(params), ...config });
}
