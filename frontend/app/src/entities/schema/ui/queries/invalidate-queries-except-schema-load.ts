import { partialMatchKey, type Query, type QueryClient } from "@tanstack/react-query";

import { schemaQueryKeys } from "@/entities/schema/ui/queries/schema.query-keys";

const requestsBeforeChange = new WeakMap<object, Promise<unknown>>();

const isSchemaLoad = (query: Query) => partialMatchKey(query.queryKey, schemaQueryKeys.loads());

function rememberRequestsBeforeChange(
  queryClient: QueryClient,
  predicate: (query: Query) => boolean
) {
  for (const query of queryClient.getQueryCache().findAll({ fetchStatus: "fetching", predicate })) {
    if (query.promise) requestsBeforeChange.set(query, query.promise);
  }
}

/**
 * Marks every cached query as stale, which refetches the ones on screen.
 *
 * The schema download is left out because the schema hash is refetched, and a changed hash starts a new download.
 */
export function invalidateQueriesExceptSchemaLoad(
  queryClient: QueryClient,
  isKeptFresh: (query: Query) => boolean = () => false
) {
  const predicate = (query: Query) => !isSchemaLoad(query) && !isKeptFresh(query);
  rememberRequestsBeforeChange(queryClient, predicate);
  return queryClient.invalidateQueries({ predicate });
}

/** Marks every cached query except the schema download as stale and refetches none, so each loads again on its next use. */
export function markQueriesStaleExceptSchemaLoad(queryClient: QueryClient) {
  const predicate = (query: Query) => !isSchemaLoad(query);
  rememberRequestsBeforeChange(queryClient, predicate);
  return queryClient.invalidateQueries({ predicate, refetchType: "none" });
}

/** Marks a query as stale again when its request was sent before the change, because the response can hold the earlier data. */
export function invalidateResponseFromBeforeChange(
  queryClient: QueryClient,
  query: Query<unknown, unknown, unknown>
) {
  if (!query.promise || requestsBeforeChange.get(query) !== query.promise) return;
  queryClient.invalidateQueries({ queryKey: query.queryKey, exact: true });
}
