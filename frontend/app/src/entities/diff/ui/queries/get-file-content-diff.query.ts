import { queryOptions, useQuery } from "@tanstack/react-query";

import { LIVE_QUERY_STALE_TIME_MS } from "@/shared/api/query-stale-time";
import type { QueryConfig } from "@/shared/api/types";

import {
  type GetFileContentDiffParams,
  getFileContentDiff,
} from "@/entities/diff/domain/use-cases/get-file-content-diff";
import { fileContentDiffKeys } from "@/entities/diff/ui/queries/diff.query-keys";

export function getFileContentDiffQueryOptions(params: GetFileContentDiffParams) {
  return queryOptions({
    queryKey: fileContentDiffKeys.detail(params),
    queryFn: () => getFileContentDiff(params),
    staleTime: LIVE_QUERY_STALE_TIME_MS,
  });
}

export function useGetFileContentDiff(
  params: GetFileContentDiffParams,
  config?: QueryConfig<typeof getFileContentDiffQueryOptions>
) {
  return useQuery({ ...getFileContentDiffQueryOptions(params), ...config });
}
