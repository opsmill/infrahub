import { tz } from "@date-fns/tz";
import { differenceInCalendarDays } from "date-fns";

import { supportedTimezone } from "@/shared/utils/date";

import type { LicenseInfo } from "@/entities/license/domain/model/license";

// The texts wait for a product review, so every label of the license status entry and page lives here.
export const LICENSE_STATUS_TEXT = {
  menuEntry: "License status",
  pageTitle: "License",
  period: "License period",
  startDate: "Start date",
  endDate: "End date",
  deploymentId: "Deployment ID",
  agreementLink: "License agreement",
} as const;

// Shown when the API returns no label for the situation.
const STATUS_TEXT: Record<LicenseInfo["status"], string> = {
  not_required: "Not required",
  valid: "Valid",
  invalid: "Not valid",
  unknown: "Could not be determined",
};

// shortcut: keyed on the evaluation kinds the Infrahub Enterprise license service names today, move the texts to the license service once it can send them.
const EVALUATION_KINDS = new Set(["evaluation", "evaluation_ended"]);

const EVALUATION_TEXT = {
  expiredLabel: "Evaluation expired",
  runningNote:
    "During the evaluation period, you can run Infrahub Enterprise with all its features.",
  expiredNote:
    "Infrahub continues to run after the evaluation expires, but using it in a production environment requires a license from OpsMill.",
} as const;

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

interface LicenseStateTag {
  label: string;
  tone: "success" | "warning" | "neutral";
  note: string | null;
}

interface LicensePeriod {
  start: string | null;
  end: { day: string; timing: string } | null;
  progress: { elapsedMs: number; lengthMs: number } | null;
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

/** Returns the name of the situation, the tone of its badge on the license page and what the situation allows, when it needs saying. */
export function licenseStateTag(license: LicenseInfo): LicenseStateTag {
  const label = statusText(license);
  const note = evaluationNote(license);
  switch (license.status) {
    case "valid":
      return { label, tone: "success", note };
    case "invalid":
      return { label, tone: "warning", note };
    default:
      return { label, tone: "neutral", note };
  }
}

/**
 * Returns each date of the license or evaluation that the API returns, or `null` when it returns neither.
 * The days left or since the end are calendar days in the viewer's time zone, the one `formatDay` uses.
 */
export function licensePeriod(
  license: LicenseInfo,
  formatDay: FormatDay,
  clock: ViewerClock
): LicensePeriod | null {
  const { starts_at, ends_at } = license;
  if (starts_at === null && ends_at === null) {
    return null;
  }

  const endedWord = isExpiredEvaluation(license) ? "expired" : "ended";
  return {
    start: starts_at === null ? null : formatDay(starts_at),
    end:
      ends_at === null
        ? null
        : { day: formatDay(ends_at), timing: endTiming(ends_at, clock, endedWord) },
    progress: starts_at === null || ends_at === null ? null : progress(starts_at, ends_at, clock),
  };
}

function progress(startsAt: string, endsAt: string, { now }: ViewerClock) {
  const startMs = Date.parse(startsAt);
  const lengthMs = Date.parse(endsAt) - startMs;
  return { elapsedMs: Math.min(Math.max(now.getTime() - startMs, 0), lengthMs), lengthMs };
}

function statusText(license: LicenseInfo): string {
  if (isExpiredEvaluation(license)) {
    return EVALUATION_TEXT.expiredLabel;
  }
  return license.label ?? STATUS_TEXT[license.status];
}

function isEvaluation({ kind }: LicenseInfo): boolean {
  return kind !== null && EVALUATION_KINDS.has(kind);
}

function isExpiredEvaluation(license: LicenseInfo): boolean {
  return isEvaluation(license) && license.status === "invalid";
}

function evaluationNote(license: LicenseInfo): string | null {
  if (!isEvaluation(license)) {
    return null;
  }
  return license.status === "invalid" ? EVALUATION_TEXT.expiredNote : EVALUATION_TEXT.runningNote;
}

function endTiming(endsAt: string, clock: ViewerClock, endedWord: "ended" | "expired"): string {
  const daysLeft = daysUntil(endsAt, clock);
  if (daysLeft !== null) {
    return daysLeft === 0 ? "ends today" : `${dayCount(daysLeft)} left`;
  }

  const daysAgo = calendarDaysBetween(endsAt, clock.now, clock.timezone);
  return daysAgo === 0 ? `${endedWord} today` : `${endedWord} ${dayCount(daysAgo)} ago`;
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
