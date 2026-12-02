import type { PaginationParams } from "@/shared/api/types";

import type { SearchAnywhereParams } from "@/entities/navigation/domain/use-cases/search-anywhere";
import type { SearchDocsParams } from "@/entities/navigation/domain/use-cases/search-docs";
import {
  type ObjectKeysBaseParams,
  objectQueryKeys,
} from "@/entities/nodes/object/ui/queries/object.query-keys";

export type SearchObjectsKeyParams = Omit<SearchAnywhereParams, keyof PaginationParams>;

export type SearchResultsPageKeyParams = SearchObjectsKeyParams & Required<PaginationParams>;

export interface SearchResultObjectsKeyParams extends ObjectKeysBaseParams {
  objectIds: string[];
}

export const searchAnywhereQueryKeys = {
  objects: ({ branchName, search, atDate, caseSensitive }: SearchObjectsKeyParams) => [
    branchName,
    atDate,
    "search-objects",
    search,
    caseSensitive,
  ],
  results: (params: SearchObjectsKeyParams) => ["search-results", params],
  resultsPage: (params: SearchResultsPageKeyParams) => ["search-results", params],
  // Under the object keys, so a node creation, update or deletion reloads the rows that display nodes.
  resultObjects: ({ objectIds, ...params }: SearchResultObjectsKeyParams) => [
    ...objectQueryKeys.lists(params),
    "search-result-objects",
    { objectIds },
  ],
  docs: ({ query, limit }: SearchDocsParams) => ["search-docs", query, limit],
} as const;
