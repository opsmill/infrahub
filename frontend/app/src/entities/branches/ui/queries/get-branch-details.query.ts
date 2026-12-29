import { queryOptions, useQuery } from "@tanstack/react-query";

import { LIVE_QUERY_STALE_TIME_MS } from "@/shared/api/query-stale-time";

import {
  type GetBranchDetailsParams,
  getBranchDetails,
} from "@/entities/branches/domain/use-cases/get-branch-details";
import { branchesQueryKeys } from "@/entities/branches/ui/queries/branch.query-keys";

export function getBranchDetailsQueryOptions(params: GetBranchDetailsParams) {
  return queryOptions({
    queryKey: branchesQueryKeys.details(params),
    queryFn: () => getBranchDetails(params),
    staleTime: LIVE_QUERY_STALE_TIME_MS,
  });
}

export function useGetBranchDetails(params: GetBranchDetailsParams) {
  return useQuery(getBranchDetailsQueryOptions(params));
}
