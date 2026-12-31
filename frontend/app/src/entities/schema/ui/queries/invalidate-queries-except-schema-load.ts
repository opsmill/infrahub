import {
  partialMatchKey,
  type Query,
  type QueryClient,
  type QueryKey,
} from "@tanstack/react-query";

import {
  DEFAULT_QUERY_STALE_TIME_MS,
  displayQueryStaleTime,
  recordChange,
} from "@/shared/api/query-stale-time";

import {
  type LoadSchemaQueryKeyParams,
  schemaQueryKeys,
} from "@/entities/schema/ui/queries/schema.query-keys";

const SHARED_STALE_TIMES: unknown[] = [DEFAULT_QUERY_STALE_TIME_MS, displayQueryStaleTime];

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
  recordChange();
  rememberRequestsBeforeChange(queryClient, predicate);
  return queryClient.invalidateQueries({ predicate });
}

/**
 * Whether a query uses one of the two shared stale times.
 *
 * Both count, because a query that a page and a form read keeps only the stale time of its last reader.
 */
export function usesSharedStaleTime(query: { options: object }) {
  return "staleTime" in query.options && SHARED_STALE_TIMES.includes(query.options.staleTime);
}

/**
 * Marks the queries that use a shared stale time as stale and refetches none, so each loads again on its next use.
 *
 * A query with a stale time of its own is left out, because that time already says when its data is too old.
 */
export function markQueriesStale(queryClient: QueryClient) {
  recordChange();
  return markStale(queryClient, usesSharedStaleTime);
}

/** Does the same for the queries off screen only, for when the user can have changed data elsewhere. */
export function markOffScreenQueriesStale(queryClient: QueryClient) {
  return markStale(queryClient, (query) => usesSharedStaleTime(query) && !query.isActive());
}

function markStale(queryClient: QueryClient, isAffected: (query: Query) => boolean) {
  const predicate = (query: Query) => isAffected(query) && !isSchemaLoad(query);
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
