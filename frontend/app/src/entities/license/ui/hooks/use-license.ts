import { tz } from "@date-fns/tz";
import { endOfDay } from "date-fns";
import React from "react";

import { useFormatDate } from "@/shared/context/date-preferences-context";
import { supportedTimezone } from "@/shared/utils/date";

import { useGetAppInfo } from "@/entities/config/ui/queries/get-app-info.query";
import { readLicense } from "@/entities/license/domain/rules/read-license";

/** Returns the license of `/api/info` (`null` until it loads or when it is malformed), the deployment ID, the formatter for its dates and the time zone it uses. */
export function useLicense() {
  const { data } = useGetAppInfo();
  const { formatDate, timezone } = useFormatDate();

  return {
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

    const zone = supportedTimezone(timezone);
    const midnight = endOfDay(now, zone ? { in: tz(zone) } : undefined).getTime() + 1;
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
