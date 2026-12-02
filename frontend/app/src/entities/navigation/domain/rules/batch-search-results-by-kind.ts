import { chunk } from "remeda";

interface SearchResult {
  id: string;
  kind: string;
}

export interface BatchedSearchResult {
  node: SearchResult;
  batchIds: string[];
}

/** Pairs each search result with the ids of the results of its kind within its batch of `batchSize` rows. */
export function batchSearchResultsByKind(
  results: SearchResult[],
  batchSize: number
): BatchedSearchResult[] {
  // Batches follow the position in the list, so loading more results keeps the ids of the earlier rows.
  return chunk(results, batchSize).flatMap((batch) =>
    batch.map((node) => ({
      node,
      batchIds: batch.filter(({ kind }) => kind === node.kind).map(({ id }) => id),
    }))
  );
}
