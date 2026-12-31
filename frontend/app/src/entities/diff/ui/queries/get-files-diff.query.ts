import { queryOptions, useQuery } from "@tanstack/react-query";

import { displayQueryStaleTime } from "@/shared/api/query-stale-time";
import type { QueryConfig } from "@/shared/api/types";

import {
  type GetFilesDiffParams,
  getFilesDiff,
} from "@/entities/diff/domain/use-cases/get-files-diff";
import { filesDiffKeys } from "@/entities/diff/ui/queries/diff.query-keys";

export function getFilesDiffQueryOptions({ branchName }: GetFilesDiffParams) {
  return queryOptions({
    queryKey: filesDiffKeys.list(branchName),
    queryFn: () => getFilesDiff({ branchName }),
    staleTime: displayQueryStaleTime,
  });
}

export function useGetFilesDiff(
  params: GetFilesDiffParams,
  config?: QueryConfig<typeof getFilesDiffQueryOptions>
) {
  return useQuery({ ...getFilesDiffQueryOptions(params), ...config });
}
