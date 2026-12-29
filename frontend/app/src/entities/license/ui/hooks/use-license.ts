import React from "react";

import { useFormatDate } from "@/shared/context/date-preferences-context";

import { useGetAppInfo } from "@/entities/config/ui/queries/get-app-info.query";
import { nextCalendarDay } from "@/entities/license/domain/rules/license-status";
import { readLicense } from "@/entities/license/domain/rules/read-license";

/** Returns the license of `/api/info` (`null` until it loads or when it is malformed), the deployment ID, the formatter for its dates and the time zone it uses. */
export function useLicense() {
  const { data, isPending, isError, isFetching, refetch } = useGetAppInfo();
  const { formatDate, timezone } = useFormatDate();

  return {
    isPending,
    isError,
    isFetching,
    refetch,
    license: data ? readLicense(data.license) : null,
    deploymentId: data?.deployment_id ?? null,
    formatDay: (date: string) => formatDate(date, "date"),
    timezone,
  };
}

/** The day count changes at the viewer's midnight even when the API returns the same license. */
export function useLicenseWithClock() {
  const { timezone, ...details } = useLicense();
  const endsAt = details.license?.ends_at;
  const [now, setNow] = React.useState(() => new Date());

  React.useEffect(() => {
    if (!endsAt) return;

    const midnight = nextCalendarDay({ now, timezone });
    const end = Date.parse(endsAt);
    const next = end > now.getTime() ? Math.min(midnight, end) : midnight;
    const tick = () => setNow(new Date());
    const timer = window.setTimeout(tick, next - Date.now());
    document.addEventListener("visibilitychange", tick);

    return () => {
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", tick);
    };
  }, [endsAt, now, timezone]);

  return { ...details, clock: { now, timezone } };
}
