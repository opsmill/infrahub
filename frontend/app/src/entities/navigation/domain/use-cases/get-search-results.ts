import {
  type GetSearchResultsFromApiParams,
  getSearchResultsFromApi,
} from "@/entities/navigation/api/get-search-results-from-api";
import type { ObjectResult } from "@/entities/navigation/domain/use-cases/search-anywhere";

export type GetSearchResultsParams = Omit<GetSearchResultsFromApiParams, "withParentPrefixes">;

export type SearchResultsBatch = {
  matchingObjects: Array<ObjectResult>;
  hasMore: boolean;
  parentPrefixes: Array<ObjectResult> | null;
};

export type GetSearchResults = (params: GetSearchResultsParams) => Promise<SearchResultsBatch>;

export const getSearchResults: GetSearchResults = async ({ limit, offset, ...params }) => {
  const { data, errors } = await getSearchResultsFromApi({
    ...params,
    offset,
    // One row more than the limit, never displayed, tells whether another batch exists.
    limit: limit + 1,
    // The page lists the parent prefixes once, above the objects, so only the first batch reads them.
    withParentPrefixes: offset === 0,
  });

  if (errors) {
    throw new Error(errors.map((e) => e.message).join("; "));
  }

  const { InfrahubSearchAnywhere } = data;
  const objects = InfrahubSearchAnywhere.edges?.map(({ node }) => node) ?? [];

  return {
    matchingObjects: objects.slice(0, limit),
    hasMore: objects.length > limit,
    parentPrefixes: InfrahubSearchAnywhere.parent_prefixes?.map(({ node }) => node) ?? null,
  };
};
