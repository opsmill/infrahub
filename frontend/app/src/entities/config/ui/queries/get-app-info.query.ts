import { queryOptions, useQuery } from "@tanstack/react-query";

import { getAppInfo } from "@/entities/config/domain/use-cases/get-app-info";

export const APP_INFO_QUERY_KEY = ["app-info"] as const;

// The license status changes with the clock, so a tab left open must pick it up without a reload.
const REFETCH_INTERVAL_MS = 60 * 60 * 1000;

// The server decides when the license period has ended, so the read after the end waits for its clock too.
const AFTER_LICENSE_END_MS = 5 * 1000;

type AppInfo = Awaited<ReturnType<typeof getAppInfo>>;

/** Returns the wait before the next read: an hour, or until just after the license period ends when that comes first. */
export function appInfoRefetchIntervalMs(appInfo: AppInfo | undefined, now: number): number {
  const endsAt = appInfo?.license?.ends_at;
  const untilEnd = typeof endsAt === "string" ? Date.parse(endsAt) - now : Number.NaN;

  return untilEnd > 0 && untilEnd < REFETCH_INTERVAL_MS
    ? untilEnd + AFTER_LICENSE_END_MS
    : REFETCH_INTERVAL_MS;
}

export const getAppInfoQueryOptions = () => {
  return queryOptions({
    queryKey: APP_INFO_QUERY_KEY,
    queryFn: getAppInfo,
    staleTime: 5 * 60 * 1000,
    refetchInterval: (query) => appInfoRefetchIntervalMs(query.state.data, Date.now()),
    refetchOnWindowFocus: "always",
  });
};

export const useGetAppInfo = () => {
  return useQuery(getAppInfoQueryOptions());
};
