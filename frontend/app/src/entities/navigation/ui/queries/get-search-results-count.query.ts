import { queryOptions, useQuery } from "@tanstack/react-query";
import { useAtomValue } from "jotai";

import type { ContextParams } from "@/shared/api/types";
import { datetimeAtom } from "@/shared/stores/time.atom";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { getSearchResultsCount } from "@/entities/navigation/domain/use-cases/get-search-results-count";
import { SEARCH_RESULTS_STALE_TIME_MS } from "@/entities/navigation/ui/queries/get-search-results.query";
import {
  type SearchResultsKeyParams,
  searchResultsQueryKeys,
} from "@/entities/navigation/ui/queries/search-results.query-keys";

export function getSearchResultsCountQueryOptions(params: SearchResultsKeyParams) {
  return queryOptions({
    queryKey: searchResultsQueryKeys.count(params),
    queryFn: () => getSearchResultsCount(params),
    refetchOnWindowFocus: false,
    staleTime: SEARCH_RESULTS_STALE_TIME_MS,
  });
}

export function useGetSearchResultsCount(
  params: Omit<SearchResultsKeyParams, keyof ContextParams>,
  config?: { enabled?: boolean }
) {
  const { currentBranch } = useCurrentBranch();
  const timeMachineDate = useAtomValue(datetimeAtom);

  return useQuery({
    ...getSearchResultsCountQueryOptions({
      branchName: currentBranch.name,
      atDate: timeMachineDate,
      ...params,
    }),
    enabled: params.search !== "" && (config?.enabled ?? true),
  });
}
