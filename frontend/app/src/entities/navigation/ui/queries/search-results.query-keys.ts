import type { GetSearchResultsParams } from "@/entities/navigation/domain/use-cases/get-search-results";

export type SearchResultsKeyParams = Omit<GetSearchResultsParams, "limit" | "offset">;

export const searchResultsQueryKeys = {
  list: (params: SearchResultsKeyParams) => ["search-results", "list", params],
} as const;
