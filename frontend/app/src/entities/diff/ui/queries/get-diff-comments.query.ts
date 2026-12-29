import { queryOptions, useQuery } from "@tanstack/react-query";

import { LIVE_QUERY_STALE_TIME_MS } from "@/shared/api/query-stale-time";
import type { QueryConfig } from "@/shared/api/types";

import {
  type GetDiffCommentsParams,
  getDiffComments,
} from "@/entities/diff/domain/use-cases/get-diff-comments";
import { diffCommentsKeys } from "@/entities/diff/ui/queries/diff.query-keys";

export function getDiffCommentsQueryOptions(params: GetDiffCommentsParams) {
  return queryOptions({
    queryKey: diffCommentsKeys.detail(params),
    queryFn: () => getDiffComments(params),
    staleTime: LIVE_QUERY_STALE_TIME_MS,
  });
}

export function useGetDiffComments(
  params: GetDiffCommentsParams,
  config?: QueryConfig<typeof getDiffCommentsQueryOptions>
) {
  return useQuery({ ...getDiffCommentsQueryOptions(params), ...config });
}
