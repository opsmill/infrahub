import {
  type GetSearchResultsFromApiParams,
  getSearchResultsFirstBatchFromApi,
  getSearchResultsNextBatchFromApi,
} from "@/entities/navigation/api/get-search-results-from-api";
import type {
  ObjectResult,
  SearchAnywhereResult,
} from "@/entities/navigation/domain/use-cases/search-anywhere";

export type GetSearchResultsParams = GetSearchResultsFromApiParams;

export type GetSearchResultsResult = SearchAnywhereResult;

export type GetSearchResults = (params: GetSearchResultsParams) => Promise<GetSearchResultsResult>;

type GraphqlErrors = ReadonlyArray<{ message: string }> | undefined;

const throwOnErrors = (errors: GraphqlErrors) => {
  if (errors) {
    throw new Error(errors.map((e) => e.message).join("; "));
  }
};

export const getSearchResults: GetSearchResults = async ({ limit, offset, ...params }) => {
  // One row more than the limit, never displayed, tells whether another batch exists.
  const request = { ...params, limit: limit + 1 };

  if (offset === 0) {
    const { data, errors } = await getSearchResultsFirstBatchFromApi(request);
    throwOnErrors(errors);
    const { edges, parent_prefixes } = data.InfrahubSearchAnywhere;
    return toBatch(
      edges.map(({ node }) => node),
      parent_prefixes?.map(({ node }) => node) ?? null,
      limit
    );
  }

  const { data, errors } = await getSearchResultsNextBatchFromApi({ ...request, offset });
  throwOnErrors(errors);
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
