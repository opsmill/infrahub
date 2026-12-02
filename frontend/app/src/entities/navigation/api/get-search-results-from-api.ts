import { graphql, graphqlClient } from "@/shared/api/graphql/client";
import type { ContextParams } from "@/shared/api/types";

const SEARCH_RESULTS = graphql(`
  query SearchResults(
    $search: String!
    $limit: Int!
    $offset: Int!
    $caseSensitive: Boolean!
    $withParentPrefixes: Boolean!
  ) {
    InfrahubSearchAnywhere(
      q: $search
      limit: $limit
      offset: $offset
      partial_match: true
      case_sensitive: $caseSensitive
    ) {
      edges {
        node {
          id
          kind
        }
      }
      parent_prefixes @include(if: $withParentPrefixes) {
        node {
          id
          kind
        }
      }
    }
  }
`);

export interface GetSearchResultsFromApiParams extends ContextParams {
  search: string;
  caseSensitive: boolean;
  limit: number;
  offset: number;
  withParentPrefixes: boolean;
}

export function getSearchResultsFromApi({
  branchName,
  atDate,
  ...variables
}: GetSearchResultsFromApiParams) {
  return graphqlClient.query({
    query: SEARCH_RESULTS,
    variables,
    context: {
      branch: branchName,
      date: atDate,
    },
  });
}
