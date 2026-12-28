import {
  infiniteQueryOptions,
  queryOptions,
  useInfiniteQuery,
  useQuery,
} from "@tanstack/react-query";
import { useAtomValue } from "jotai";

import type { PaginationParams } from "@/shared/api/types";

import { BRANCHES_PER_PAGE } from "@/entities/branches/api/get-branches-from-api";
import { excludeBranches } from "@/entities/branches/domain/rules/exclude-branches";
import {
  type GetBranchesParams,
  getAllBranches,
  getBranches,
} from "@/entities/branches/domain/use-cases/get-branches";
import { deletingBranchNamesState } from "@/entities/branches/stores";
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
  const deletingBranchNames = useAtomValue(deletingBranchNamesState);

  return useInfiniteQuery({
    ...getBranchesInfiniteQueryOptions(params),
    // Applied on read, because a cached page with a branch less would pass for the last page.
    select: (data) => ({
      ...data,
      pages: data.pages.map((page) => excludeBranches(page, deletingBranchNames)),
    }),
  });
}

// Non-paginated query for branch selector and provider (fetches all branches)
// TODO: can be removed once we remove branchesState atom to use pagination within selectors
export function getAllBranchesQueryOptions() {
  return queryOptions({
    queryKey: branchesQueryKeys.all,
    queryFn: getAllBranches,
  });
}

export function useGetBranches() {
  const deletingBranchNames = useAtomValue(deletingBranchNamesState);

  return useQuery({
    ...getAllBranchesQueryOptions(),
    select: (branches) => excludeBranches(branches, deletingBranchNames),
  });
}
