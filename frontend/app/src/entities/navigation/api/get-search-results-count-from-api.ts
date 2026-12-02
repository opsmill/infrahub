import { graphql, graphqlClient } from "@/shared/api/graphql/client";
import type { ContextParams } from "@/shared/api/types";

const SEARCH_RESULTS_COUNT = graphql(`
  query SearchResultsCount($search: String!, $caseSensitive: Boolean!) {
    InfrahubSearchAnywhere(q: $search, partial_match: true, case_sensitive: $caseSensitive) {
      total_count
    }
  }
`);

export interface GetSearchResultsCountFromApiParams extends ContextParams {
  search: string;
  caseSensitive: boolean;
}

export function getSearchResultsCountFromApi({
  branchName,
  atDate,
  ...variables
}: GetSearchResultsCountFromApiParams) {
  return graphqlClient.query({
    query: SEARCH_RESULTS_COUNT,
    variables,
    context: {
      branch: branchName,
      date: atDate,
      // The count is optional on the page, which hides the number when it fails.
      processErrorMessage: () => {},
    },
  });
}
