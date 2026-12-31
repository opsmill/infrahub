import {
  infiniteQueryOptions,
  queryOptions,
  useInfiniteQuery,
  useQuery,
} from "@tanstack/react-query";
import { useAtomValue } from "jotai";

import type { PaginationParams } from "@/shared/api/types";
import { store } from "@/shared/stores";

import { BRANCHES_PER_PAGE } from "@/entities/branches/api/get-branches-from-api";
import { excludeBranches } from "@/entities/branches/domain/rules/exclude-branches";
import { getActiveMergeStatus } from "@/entities/branches/domain/rules/get-active-merge-status";
import {
  fetchAllBranches,
  type GetBranchesParams,
  getBranches,
} from "@/entities/branches/domain/use-cases/get-branches";
import { branchesState } from "@/entities/branches/stores";
import { branchesQueryKeys } from "@/entities/branches/ui/queries/branch.query-keys";
import { deletingBranchIdsState } from "@/entities/branches/ui/stores/listed-branches.atom";

const DELETING_BRANCH_RELOAD_INTERVAL_MS = 5000;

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
  const deletingBranchIds = useAtomValue(deletingBranchIdsState);

  return useInfiniteQuery({
    ...getBranchesInfiniteQueryOptions(params),
    // Applied on read, because a cached page with a branch less would pass for the last page.
    select: (data) => ({
      ...data,
      pages: data.pages.map((page) => excludeBranches(page, deletingBranchIds)),
    }),
    // The next page is requested by offset, which moves once the server stops listing a deleted branch.
    refetchInterval: ({ state }) => {
      const loaded = state.data?.pages.flat() ?? [];
      const hasDeletingBranch = excludeBranches(loaded, deletingBranchIds).length < loaded.length;
      return hasDeletingBranch ? DELETING_BRANCH_RELOAD_INTERVAL_MS : false;
    },
  });
}

// Non-paginated query for branch selector and provider (fetches all branches)
// TODO: can be removed once we remove branchesState atom to use pagination within selectors
export function getAllBranchesQueryOptions() {
  return queryOptions({
    queryKey: branchesQueryKeys.all,
    queryFn: async () => {
      const branches = await fetchAllBranches();
      store.set(branchesState, branches);
      return branches;
    },
  });
}

const MERGE_REFRESH_INTERVAL_MS = 10_000;

export function useGetBranches({ watchMerge = false } = {}) {
  const deletingBranchIds = useAtomValue(deletingBranchIdsState);

  return useQuery({
    ...getAllBranchesQueryOptions(),
    select: (branches) => excludeBranches(branches, deletingBranchIds),
    refetchInterval: watchMerge
      ? ({ state }) =>
          state.data && getActiveMergeStatus(state.data) ? MERGE_REFRESH_INTERVAL_MS : false
      : false,
  });
}
