import { tz } from "@date-fns/tz";
import { differenceInCalendarDays } from "date-fns";

import { supportedTimezone } from "@/shared/utils/date";

import type { LicenseInfo } from "@/entities/license/domain/model/license";

// shortcut: keyed on the evaluation kinds the Infrahub Enterprise license service names today, move the texts to the license service once it can send them.
const EVALUATION_KINDS = new Set(["evaluation", "evaluation_ended"]);

/** The viewer's clock and time zone, which decide the calendar day of today and of the end date. */
export interface ViewerClock {
  now: Date;
  timezone: string | null;
}

function isEvaluation({ kind }: LicenseInfo): boolean {
  return kind !== null && EVALUATION_KINDS.has(kind);
}

export function isExpiredEvaluation(license: LicenseInfo): boolean {
  return isEvaluation(license) && license.status === "invalid";
}

/** Calendar days from today to the end date, 0 on the end date itself, or `null` once `endsAt` has passed. */
export function daysUntil(endsAt: string, { now, timezone }: ViewerClock): number | null {
  return new Date(endsAt).getTime() > now.getTime()
    ? calendarDaysBetween(now, endsAt, timezone)
    : null;
}

// A time zone the browser does not know falls back to the local one, as the date formatting does.
export function calendarDaysBetween(
  from: Date | string,
  to: Date | string,
  timezone: string | null
): number {
  const zone = supportedTimezone(timezone);
  return differenceInCalendarDays(to, from, zone ? { in: tz(zone) } : undefined);
}

const TWO_DAYS_MS = 2 * 24 * 60 * 60 * 1000;

// A local midnight can be skipped or repeated, so search elapsed time for the first change of date.
export function nextCalendarDay({ now, timezone }: ViewerClock): number {
  const calendar = new Intl.DateTimeFormat("en", { timeZone: supportedTimezone(timezone) });
  const today = calendar.format(now);
  let low = now.getTime();
  let high = low + TWO_DAYS_MS;
  while (high - low > 1) {
    const middle = Math.floor((low + high) / 2);
    if (calendar.format(middle) === today) {
      low = middle;
    } else {
      high = middle;
    }
  }
  return high;
}
