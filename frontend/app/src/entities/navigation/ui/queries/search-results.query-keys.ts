import type { GetSearchResultsCountParams } from "@/entities/navigation/domain/use-cases/get-search-results-count";

export type SearchResultsKeyParams = GetSearchResultsCountParams;

export const searchResultsQueryKeys = {
  list: ({ branchName, atDate, search, caseSensitive }: SearchResultsKeyParams) => [
    branchName,
    atDate,
    "search-results",
    search,
    caseSensitive,
  ],
  count: ({ branchName, atDate, search, caseSensitive }: SearchResultsKeyParams) => [
    branchName,
    atDate,
    "search-results-count",
    search,
    caseSensitive,
  ],
} as const;
