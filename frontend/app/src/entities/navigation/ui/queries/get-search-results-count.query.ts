import { keepPreviousData, queryOptions, useQuery } from "@tanstack/react-query";
import { useAtomValue } from "jotai";

import type { ContextParams } from "@/shared/api/types";
import { datetimeAtom } from "@/shared/stores/time.atom";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { getSearchResultsCount } from "@/entities/navigation/domain/use-cases/get-search-results-count";
import {
  type SearchResultsKeyParams,
  searchResultsQueryKeys,
} from "@/entities/navigation/ui/queries/search-results.query-keys";

export function getSearchResultsCountQueryOptions(params: SearchResultsKeyParams) {
  return queryOptions({
    queryKey: searchResultsQueryKeys.count(params),
    queryFn: () => getSearchResultsCount(params),
    refetchOnWindowFocus: false,
  });
}

export function useGetSearchResultsCount(
  params: Omit<SearchResultsKeyParams, keyof ContextParams>
) {
  const { currentBranch } = useCurrentBranch();
  const timeMachineDate = useAtomValue(datetimeAtom);

  return useQuery({
    ...getSearchResultsCountQueryOptions({
      branchName: currentBranch.name,
      atDate: timeMachineDate,
      ...params,
    }),
    enabled: params.search !== "",
    // The results of the previous search stay, dimmed, while the user types the next one.
    placeholderData: keepPreviousData,
  });
}
