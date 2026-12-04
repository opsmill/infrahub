import {
  type SearchAnywhereFromApiParams,
  searchAnywhereFromApi,
} from "@/entities/search/api/search-from-api";
import type { SearchResultBatch } from "@/entities/search/domain/model/search-result";

export type SearchAnywhereParams = SearchAnywhereFromApiParams;

export type SearchAnywhereResult = SearchResultBatch;

export type SearchAnywhere = (params: SearchAnywhereParams) => Promise<SearchAnywhereResult>;

export const searchAnywhere: SearchAnywhere = async ({ limit, ...params }) => {
  // Fetch one more row than the limit, without displaying it, to know whether more results exist.
  const { data, errors } = await searchAnywhereFromApi({ ...params, limit: limit + 1 });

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
