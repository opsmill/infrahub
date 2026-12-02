import { partialMatchKey, type Query, type QueryClient } from "@tanstack/react-query";

import { schemaQueryKeys } from "@/entities/schema/ui/queries/schema.query-keys";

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
    predicate: (query) =>
      !partialMatchKey(query.queryKey, schemaQueryKeys.loads()) && !isKeptFresh(query),
  });
}
