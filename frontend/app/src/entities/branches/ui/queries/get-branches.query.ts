import {
  infiniteQueryOptions,
  queryOptions,
  useInfiniteQuery,
  useQuery,
} from "@tanstack/react-query";

import type { PaginationParams } from "@/shared/api/types";

import { BRANCHES_PER_PAGE } from "@/entities/branches/api/get-branches-from-api";
import { getActiveMergeStatus } from "@/entities/branches/domain/rules/get-active-merge-status";
import {
  type GetBranchesParams,
  getAllBranches,
  getBranches,
} from "@/entities/branches/domain/use-cases/get-branches";
import { branchesQueryKeys } from "@/entities/branches/ui/queries/branch.query-keys";

type GetBranchesInfiniteQueryOptionsParams = Omit<GetBranchesParams, keyof PaginationParams>;

// Paginated query for branches list view
export function getBranchesInfiniteQueryOptions(
  params: GetBranchesInfiniteQueryOptionsParams = {}
) {
  return infiniteQueryOptions({
    queryKey: branchesQueryKeys.list(params),
    queryFn: ({ pageParam }) => {
      return getBranches({
        ...params,
        offset: pageParam,
      });
    },
    initialPageParam: 0,
    getNextPageParam: (lastPage, _, lastPageParam) => {
      if (lastPage.length < BRANCHES_PER_PAGE) {
        return;
      }
      return lastPageParam + BRANCHES_PER_PAGE;
    },
  });
}

export function useGetBranchesPaginated(params: GetBranchesInfiniteQueryOptionsParams = {}) {
  return useInfiniteQuery(getBranchesInfiniteQueryOptions(params));
}

// Non-paginated query for branch selector and provider (fetches all branches)
// TODO: can be removed once we remove branchesState atom to use pagination within selectors
export function getAllBranchesQueryOptions() {
  return queryOptions({
    queryKey: branchesQueryKeys.all,
    queryFn: getAllBranches,
  });
}

const MERGE_REFRESH_INTERVAL_MS = 10_000;

export function useGetBranches({ watchMerge = false } = {}) {
  return useQuery({
    ...getAllBranchesQueryOptions(),
    refetchInterval: watchMerge
      ? ({ state }) =>
          state.data && getActiveMergeStatus(state.data) ? MERGE_REFRESH_INTERVAL_MS : false
      : false,
  });
}
