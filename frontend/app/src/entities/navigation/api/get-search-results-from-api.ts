import { graphql, graphqlClient } from "@/shared/api/graphql/client";
import type { ContextParams } from "@/shared/api/types";

const SEARCH_RESULTS_FIRST_BATCH = graphql(`
  query SearchResultsFirstBatch(
    $search: String!
    $limit: Int!
    $offset: Int!
    $caseSensitive: Boolean!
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
      parent_prefixes {
        node {
          id
          kind
        }
      }
    }
  }
`);

const SEARCH_RESULTS_NEXT_BATCH = graphql(`
  query SearchResultsNextBatch(
    $search: String!
    $limit: Int!
    $offset: Int!
    $caseSensitive: Boolean!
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
    }
  }
`);

export interface GetSearchResultsFromApiParams extends ContextParams {
  search: string;
  caseSensitive: boolean;
  limit: number;
  offset: number;
}

// The server reads the parent prefixes whenever a query names them, so only the first batch names them.
export function getSearchResultsFirstBatchFromApi({
  branchName,
  atDate,
  ...variables
}: GetSearchResultsFromApiParams) {
  return graphqlClient.query({
    query: SEARCH_RESULTS_FIRST_BATCH,
    variables,
    context: getContext({ branchName, atDate }),
  });
}

export function getSearchResultsNextBatchFromApi({
  branchName,
  atDate,
  ...variables
}: GetSearchResultsFromApiParams) {
  return graphqlClient.query({
    query: SEARCH_RESULTS_NEXT_BATCH,
    variables,
    context: getContext({ branchName, atDate }),
  });
}

const getContext = ({ branchName, atDate }: ContextParams) => ({
  branch: branchName,
  date: atDate,
  // The page shows its own message when the search fails.
  processErrorMessage: () => {},
});
