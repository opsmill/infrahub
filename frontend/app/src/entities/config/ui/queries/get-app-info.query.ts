import { queryOptions, useQuery } from "@tanstack/react-query";

import { getAppInfo } from "@/entities/config/domain/use-cases/get-app-info";

export const APP_INFO_QUERY_KEY = ["app-info"] as const;

// The license status changes with the clock, so a tab left open must pick it up without a reload.
const REFETCH_INTERVAL_MS = 60 * 60 * 1000;

// The server decides when the license period starts and ends, so the read after either waits for its clock too.
const AFTER_LICENSE_CHANGE_MS = 5 * 1000;

type AppInfo = Awaited<ReturnType<typeof getAppInfo>>;

function msUntil(date: unknown, now: number): number {
  const until = typeof date === "string" ? Date.parse(date) - now : Number.NaN;
  return until > 0 ? until : Number.POSITIVE_INFINITY;
}

/** Returns the wait before the next read: an hour, or until just after the license period starts or ends when that comes first. */
export function appInfoRefetchIntervalMs(appInfo: AppInfo | undefined, now: number): number {
  const untilChange = Math.min(
    msUntil(appInfo?.license?.starts_at, now),
    msUntil(appInfo?.license?.ends_at, now)
  );

  return untilChange < REFETCH_INTERVAL_MS
    ? untilChange + AFTER_LICENSE_CHANGE_MS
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
