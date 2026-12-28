import { queryOptions, useQuery } from "@tanstack/react-query";

import { LIVE_QUERY_STALE_TIME_MS } from "@/shared/api/query-stale-time";

import { getGlobalPreferences } from "@/entities/preferences/domain/use-cases/get-global-preferences";
import { preferencesQueryKeys } from "@/entities/preferences/ui/queries/preferences.query-keys";

export function getGlobalPreferencesQueryOptions() {
  return queryOptions({
    queryKey: preferencesQueryKeys.global(),
    queryFn: getGlobalPreferences,
    // A form that starts from older values could save over a change made since they were fetched.
    staleTime: LIVE_QUERY_STALE_TIME_MS,
  });
}

export function useGlobalPreferences() {
  return useQuery(getGlobalPreferencesQueryOptions());
}
