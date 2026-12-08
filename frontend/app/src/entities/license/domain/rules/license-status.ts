import { tz } from "@date-fns/tz";
import { differenceInCalendarDays } from "date-fns";

import { supportedTimezone } from "@/shared/utils/date";

import type { LicenseInfo } from "@/entities/license/domain/model/license";

// The texts wait for a product review, so every label of the license status entry and dialog lives here.
export const LICENSE_STATUS_TEXT = {
  menuEntry: "License status",
  dialogTitle: "License",
  edition: "Edition",
  status: "Status",
  startDate: "Start date",
  endDate: "End date",
  deploymentId: "Deployment ID",
} as const;

// Shown when the API returns no label for the situation.
const STATUS_TEXT: Record<LicenseInfo["status"], string> = {
  not_required: "Not required",
  valid: "Valid",
  invalid: "Not valid",
  unknown: "Could not be determined",
};

type FormatDay = (date: string) => string;

/** The viewer's clock and time zone, which decide the calendar day of today and of the end date. */
export interface ViewerClock {
  now: Date;
  timezone: string | null;
}

interface LicenseStatusBadge {
  label: string;
  tone: "neutral" | "warning";
}

interface LicenseStatusRow {
  label: string;
  value: string;
  isCopyable?: boolean;
}

interface LicenseStatusSource {
  license: LicenseInfo;
  edition: string;
  deploymentId: string;
}

/** Returns whether the account menu offers the license status, which a deployment that needs no license does not. */
export function showsLicenseStatus(license: LicenseInfo): boolean {
  return license.status !== "not_required";
}

/** Returns the badge next to the license status entry, or `null` when nothing needs attention. */
export function licenseStatusBadge(
  license: LicenseInfo,
  clock: ViewerClock
): LicenseStatusBadge | null {
  switch (license.status) {
    case "valid": {
      const daysLeft = license.ends_at === null ? null : daysUntil(license.ends_at, clock);
      if (daysLeft === null) {
        return null;
      }
      return {
        label: daysLeft === 0 ? "Ends today" : `${dayCount(daysLeft)} left`,
        tone: "neutral",
      };
    }
    case "invalid":
      return { label: statusText(license), tone: "warning" };
    default:
      return null;
  }
}

/**
 * Returns the rows of the license dialog, with a date row only when the API returns that date.
 * The days left or since the end are calendar days in the viewer's time zone, the one `formatDay` uses.
 */
export function licenseStatusRows(
  { license, edition, deploymentId }: LicenseStatusSource,
  formatDay: FormatDay,
  clock: ViewerClock
): LicenseStatusRow[] {
  const rows: LicenseStatusRow[] = [
    { label: LICENSE_STATUS_TEXT.edition, value: edition },
    { label: LICENSE_STATUS_TEXT.status, value: statusText(license) },
  ];

  if (license.starts_at !== null) {
    rows.push({ label: LICENSE_STATUS_TEXT.startDate, value: formatDay(license.starts_at) });
  }
  if (license.ends_at !== null) {
    rows.push({
      label: LICENSE_STATUS_TEXT.endDate,
      value: endValue(license.ends_at, formatDay, clock),
    });
  }

  rows.push({ label: LICENSE_STATUS_TEXT.deploymentId, value: deploymentId, isCopyable: true });
  return rows;
}

function statusText({ label, status }: LicenseInfo): string {
  return label ?? STATUS_TEXT[status];
}

function endValue(endsAt: string, formatDay: FormatDay, clock: ViewerClock): string {
  return `${formatDay(endsAt)} (${endTiming(endsAt, clock)})`;
}

function endTiming(endsAt: string, clock: ViewerClock): string {
  const daysLeft = daysUntil(endsAt, clock);
  if (daysLeft !== null) {
    return daysLeft === 0 ? "ends today" : `${dayCount(daysLeft)} left`;
  }

  const daysAgo = calendarDaysBetween(endsAt, clock.now, clock.timezone);
  return daysAgo === 0 ? "ended today" : `ended ${dayCount(daysAgo)} ago`;
}

/** Calendar days from today to the end date, 0 on the end date itself, or `null` once `endsAt` has passed. */
function daysUntil(endsAt: string, { now, timezone }: ViewerClock): number | null {
  return new Date(endsAt).getTime() > now.getTime()
    ? calendarDaysBetween(now, endsAt, timezone)
    : null;
}

// A time zone the browser does not know falls back to the local one, as the date formatting does.
function calendarDaysBetween(
  from: Date | string,
  to: Date | string,
  timezone: string | null
): number {
  const zone = supportedTimezone(timezone);
  return differenceInCalendarDays(to, from, zone ? { in: tz(zone) } : undefined);
}

function dayCount(days: number): string {
  return days === 1 ? "1 day" : `${days} days`;
}
