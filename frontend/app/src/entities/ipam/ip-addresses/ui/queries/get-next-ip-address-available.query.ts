import { queryOptions, skipToken, useQuery } from "@tanstack/react-query";
import { useAtomValue } from "jotai";

import { LIVE_QUERY_STALE_TIME_MS } from "@/shared/api/query-stale-time";
import type { ContextParams, QueryConfig } from "@/shared/api/types";
import { datetimeAtom } from "@/shared/stores/time.atom";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { getNextIpAddressAvailable } from "@/entities/ipam/ip-addresses/domain/use-cases/get-next-ip-address-available";
import { objectQueryKeys } from "@/entities/nodes/object/ui/queries/object.query-keys";

export interface GetNextIpAddressAvailableQueryOptionsParams extends ContextParams {
  parentPrefixId?: string;
}

export function getNextIpAddressAvailableQueryOptions({
  branchName,
  atDate,
  parentPrefixId,
}: GetNextIpAddressAvailableQueryOptionsParams) {
  return queryOptions({
    queryKey: [
      ...objectQueryKeys.allWithContext({ branchName, atDate }),
      "nextIpAddressAvailable",
      parentPrefixId,
    ],
    queryFn: parentPrefixId
      ? () => getNextIpAddressAvailable({ branchName, atDate, parentPrefixId })
      : skipToken,
    staleTime: LIVE_QUERY_STALE_TIME_MS,
  });
}

export type UseGetNextIpAddressAvailableOptions = QueryConfig<
  typeof getNextIpAddressAvailableQueryOptions
>;

export function useGetNextIpAddressAvailable(
  params: Omit<GetNextIpAddressAvailableQueryOptionsParams, keyof ContextParams>,
  config?: UseGetNextIpAddressAvailableOptions
) {
  const { currentBranch } = useCurrentBranch();
  const atDate = useAtomValue(datetimeAtom);

  return useQuery({
    ...getNextIpAddressAvailableQueryOptions({
      branchName: currentBranch.name,
      atDate,
      ...params,
    }),
    ...config,
  });
}
