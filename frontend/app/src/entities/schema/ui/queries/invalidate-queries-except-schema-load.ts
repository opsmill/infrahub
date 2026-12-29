import {
  partialMatchKey,
  type Query,
  type QueryClient,
  type QueryKey,
} from "@tanstack/react-query";

import { DEFAULT_QUERY_STALE_TIME_MS } from "@/shared/api/query-stale-time";

import {
  type LoadSchemaQueryKeyParams,
  schemaQueryKeys,
} from "@/entities/schema/ui/queries/schema.query-keys";

const requestsBeforeChange = new WeakMap<object, Promise<unknown>>();

const isSchemaLoad = (query: { queryKey: QueryKey }) =>
  partialMatchKey(query.queryKey, schemaQueryKeys.loads());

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

/** Whether a query sets no stale time of its own. TanStack Query fills in the default, also for a query off screen. */
export function usesDefaultStaleTime(query: { options: object }) {
  return "staleTime" in query.options && query.options.staleTime === DEFAULT_QUERY_STALE_TIME_MS;
}

/**
 * Marks the queries that use the default stale time as stale and refetches none, so each loads again on its next use.
 *
 * A query with a stale time of its own is left out, because that time already says when its data is too old.
 */
export function markQueriesStale(queryClient: QueryClient) {
  const predicate = (query: Query) => usesDefaultStaleTime(query) && !isSchemaLoad(query);
  rememberRequestsBeforeChange(queryClient, predicate);
  return queryClient.invalidateQueries({ predicate, refetchType: "none" });
}

/** Marks the queries stale when a branch gets a new schema, because the menu and the permissions depend on it. */
export function markQueriesStaleAfterSchemaChange(
  queryClient: QueryClient,
  query: Query<unknown, unknown, unknown>
) {
  if (!isSchemaLoad(query)) return;
  const [{ schemaHash: _, ...context }] = query.queryKey.slice(-1) as [LoadSchemaQueryKeyParams];
  const hasEarlierSchema = queryClient
    .getQueryCache()
    .findAll({ queryKey: [...schemaQueryKeys.loads(), context] })
    .some((other) => other.queryHash !== query.queryHash && other.state.data !== undefined);
  if (hasEarlierSchema) markQueriesStale(queryClient);
}

/** Marks a query as stale again when its request was sent before the change, because the response can hold the earlier data. */
export function invalidateResponseFromBeforeChange(
  queryClient: QueryClient,
  query: Query<unknown, unknown, unknown>
) {
  if (!query.promise || requestsBeforeChange.get(query) !== query.promise) return;
  queryClient.invalidateQueries({ queryKey: query.queryKey, exact: true });
}
