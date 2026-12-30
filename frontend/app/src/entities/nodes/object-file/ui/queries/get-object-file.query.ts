import { queryOptions, useQuery } from "@tanstack/react-query";
import { useAtomValue } from "jotai";

import { DISPLAY_QUERY_STALE_TIME_MS } from "@/shared/api/query-stale-time";
import type { ContextParams, QueryConfig } from "@/shared/api/types";
import { datetimeAtom } from "@/shared/stores/time.atom";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import {
  type GetObjectFileParams,
  getObjectFile,
} from "@/entities/nodes/object-file/domain/use-cases/get-object-file";
import { objectFileQueryKeys } from "@/entities/nodes/object-file/ui/queries/object-file.query-keys";

export function getObjectFileQueryOptions(params: GetObjectFileParams) {
  return queryOptions({
    queryKey: objectFileQueryKeys.file(params),
    queryFn: () => getObjectFile(params),
    staleTime: DISPLAY_QUERY_STALE_TIME_MS,
  });
}

export function useGetObjectFile(
  params: Omit<GetObjectFileParams, keyof ContextParams>,
  config?: QueryConfig<typeof getObjectFileQueryOptions>
) {
  const { currentBranch } = useCurrentBranch();
  const atDate = useAtomValue(datetimeAtom);

  return useQuery({
    ...getObjectFileQueryOptions({
      ...params,
      branchName: currentBranch.name,
      atDate,
    }),
    ...config,
  });
}
