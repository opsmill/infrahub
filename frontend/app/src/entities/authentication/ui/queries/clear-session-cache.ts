import { hashKey, partialMatchKey, type Query, type QueryClient } from "@tanstack/react-query";

import { refreshAccessTokenQueryOptions } from "@/entities/authentication/ui/queries/refresh-access-token.query";
import { getConfigQueryOptions } from "@/entities/config/ui/queries/get-config.query";
import { schemaQueryKeys } from "@/entities/schema/ui/queries/schema.query-keys";

/**
 * Removes the previous session's cached queries and mutations.
 *
 * The public config, the same for every user, is kept because its reader stays on screen through a login or logout
 * without re-rendering, so it would keep reading a removed entry that no later refetch updates.
 */
export function clearSessionCache(queryClient: QueryClient) {
  const configQueryHash = hashKey(getConfigQueryOptions().queryKey);
  queryClient.getMutationCache().clear();
  queryClient.removeQueries({ predicate: (query) => query.queryHash !== configQueryHash });
}

const isSameForEveryAccount = (query: Query) =>
  [
    getConfigQueryOptions().queryKey,
    schemaQueryKeys.all,
    // Cancelling the refresh of a token signs the user out.
    refreshAccessTokenQueryOptions().queryKey,
  ].some((queryKey) => partialMatchKey(query.queryKey, queryKey));

/**
 * Drops the data and the running requests of the previous account while pages stay open, and loads the pages on screen
 * again. The schema and the public config are kept because every account reads the same.
 */
export function restartSessionCache(queryClient: QueryClient) {
  return queryClient.resetQueries({ predicate: (query) => !isSameForEveryAccount(query) });
}
