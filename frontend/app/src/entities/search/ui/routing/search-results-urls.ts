import { createSerializer, parseAsBoolean, parseAsString } from "nuqs";

import { constructPath } from "@/shared/api/rest/fetch";

export const SEARCH_RESULTS_PATH = "/search";

export const SearchResultsParsers = {
  search: parseAsString.withDefault(""),
  caseSensitive: parseAsBoolean.withDefault(false),
} as const;

export const SearchResultsUrlKeys = {
  search: "q",
  caseSensitive: "case_sensitive",
} as const;

const serializeSearchResultsParams = createSerializer(SearchResultsParsers, {
  urlKeys: SearchResultsUrlKeys,
});

interface SearchResultsUrlParams {
  search: string;
  caseSensitive: boolean;
}

export function getSearchResultsUrl({ search, caseSensitive }: SearchResultsUrlParams): string {
  return constructPath(
    serializeSearchResultsParams(SEARCH_RESULTS_PATH, { search, caseSensitive })
  );
}
