import { infiniteQueryOptions, keepPreviousData, useInfiniteQuery } from "@tanstack/react-query";
import { useAtomValue } from "jotai";

import type { ContextParams } from "@/shared/api/types";
import { datetimeAtom } from "@/shared/stores/time.atom";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { getSearchResults } from "@/entities/navigation/domain/use-cases/get-search-results";
import {
  type SearchResultsKeyParams,
  searchResultsQueryKeys,
} from "@/entities/navigation/ui/queries/search-results.query-keys";

export const SEARCH_RESULTS_BATCH_SIZE = 30;

export const SEARCH_RESULTS_STALE_TIME_MS = 30_000;

export function getSearchResultsInfiniteQueryOptions(params: SearchResultsKeyParams) {
  return infiniteQueryOptions({
    queryKey: searchResultsQueryKeys.list(params),
    queryFn: ({ pageParam }) =>
      getSearchResults({ ...params, limit: SEARCH_RESULTS_BATCH_SIZE, offset: pageParam }),
    initialPageParam: 0,
    getNextPageParam: (lastBatch, _, lastOffset) =>
      lastBatch.hasMore ? lastOffset + SEARCH_RESULTS_BATCH_SIZE : undefined,
    // Coming back to the results soon after, from another tab or with Back, shows them without reloading every batch.
    refetchOnWindowFocus: false,
    staleTime: SEARCH_RESULTS_STALE_TIME_MS,
  });
}

export function useGetSearchResults(params: Omit<SearchResultsKeyParams, keyof ContextParams>) {
  const { currentBranch } = useCurrentBranch();
  const timeMachineDate = useAtomValue(datetimeAtom);

  return useInfiniteQuery({
    ...getSearchResultsInfiniteQueryOptions({
      branchName: currentBranch.name,
      atDate: timeMachineDate,
      ...params,
    }),
    enabled: params.search !== "",
    // The results of the previous search stay, dimmed, while the user types the next one.
    placeholderData: keepPreviousData,
  });
}
