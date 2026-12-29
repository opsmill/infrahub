import { partialMatchKey, type Query, type QueryClient } from "@tanstack/react-query";

import { schemaQueryKeys } from "@/entities/schema/ui/queries/schema.query-keys";

const isSchemaLoad = (query: Query) => partialMatchKey(query.queryKey, schemaQueryKeys.loads());

/**
 * Marks every cached query as stale, which refetches the ones on screen.
 *
 * The schema download is left out because the schema hash is refetched, and a changed hash starts a new download.
 */
export function invalidateQueriesExceptSchemaLoad(
  queryClient: QueryClient,
  isKeptFresh: (query: Query) => boolean = () => false
) {
  return queryClient.invalidateQueries({
    predicate: (query) => !isSchemaLoad(query) && !isKeptFresh(query),
  });
}

/** Marks every cached query except the schema download as stale and refetches none, so each loads again on its next use. */
export function markQueriesStaleExceptSchemaLoad(queryClient: QueryClient) {
  return queryClient.invalidateQueries({
    predicate: (query) => !isSchemaLoad(query),
    refetchType: "none",
  });
}
