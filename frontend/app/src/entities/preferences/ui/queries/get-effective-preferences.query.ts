import { queryOptions, useQuery } from "@tanstack/react-query";

import { LIVE_QUERY_STALE_TIME_MS } from "@/shared/api/query-stale-time";

import { getEffectivePreferences } from "@/entities/preferences/domain/use-cases/get-effective-preferences";
import { preferencesQueryKeys } from "@/entities/preferences/ui/queries/preferences.query-keys";

export function getEffectivePreferencesQueryOptions() {
  return queryOptions({
    queryKey: preferencesQueryKeys.effective(),
    queryFn: getEffectivePreferences,
    // A form that starts from older values could save over a change made since they were fetched.
    staleTime: LIVE_QUERY_STALE_TIME_MS,
  });
}

export function useGetEffectivePreferences() {
  return useQuery(getEffectivePreferencesQueryOptions());
}
