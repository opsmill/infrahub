import {
  type GetSearchResultsFromApiParams,
  getSearchResultsFirstBatchFromApi,
  getSearchResultsNextBatchFromApi,
} from "@/entities/search/api/get-search-results-from-api";
import type {
  ObjectResult,
  SearchAnywhereResult,
} from "@/entities/search/domain/use-cases/search-anywhere";

export type GetSearchResultsParams = GetSearchResultsFromApiParams;

export type GetSearchResultsResult = SearchAnywhereResult;

export type GetSearchResults = (params: GetSearchResultsParams) => Promise<GetSearchResultsResult>;

export const getSearchResults: GetSearchResults = async ({ limit, offset, ...params }) => {
  // One row more than the limit, never displayed, tells whether another batch exists.
  const request = { ...params, limit: limit + 1 };

  if (offset === 0) {
    const { data } = await getSearchResultsFirstBatchFromApi(request);
    const { edges, parent_prefixes } = data.InfrahubSearchAnywhere;
    return toBatch(
      edges.map(({ node }) => node),
      parent_prefixes?.map(({ node }) => node) ?? null,
      limit
    );
  }

  const { data } = await getSearchResultsNextBatchFromApi({ ...request, offset });
  return toBatch(
    data.InfrahubSearchAnywhere.edges.map(({ node }) => node),
    null,
    limit
  );
};

const toBatch = (
  objects: ObjectResult[],
  parentPrefixes: ObjectResult[] | null,
  limit: number
): GetSearchResultsResult => ({
  matchingObjects: objects.slice(0, limit),
  hasMore: objects.length > limit,
  parentPrefixes,
});
