import type { LicenseInfo } from "@/entities/license/domain/model/license";
import {
  calendarDaysBetween,
  daysUntil,
  isExpiredEvaluation,
  type ViewerClock,
} from "@/entities/license/domain/rules/license-status";

export const LICENSE_STATUS_TEXT = {
  menuEntry: "License",
  pageTitle: "License",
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
  unknown: "Status unavailable",
};

const EVALUATION_TEXT = {
  expiredLabel: "Evaluation expired",
  expiredNote:
    "This deployment keeps running after the evaluation period has expired. To continue using Infrahub Enterprise, contact OpsMill.",
} as const;

type FormatDay = (date: string) => string;

interface LicenseStatusBadge {
  label: string;
  tone: "warning" | "danger";
}

interface LicenseStateTag {
  label: string;
  tone: "success" | "danger" | "neutral";
  note: string | null;
}

interface LicensePeriod {
  start: string | null;
  end: { day: string; timing: string | null } | null;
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
        tone: "warning",
      };
    }
    case "invalid":
      return { label: statusText(license), tone: "danger" };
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
      return { label, tone: "danger", note };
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
  };
}

function statusText(license: LicenseInfo): string {
  if (isExpiredEvaluation(license)) {
    return EVALUATION_TEXT.expiredLabel;
  }
  return license.label ?? STATUS_TEXT[license.status];
}

function evaluationNote(license: LicenseInfo): string | null {
  return isExpiredEvaluation(license) ? EVALUATION_TEXT.expiredNote : null;
}

function endTiming(
  endsAt: string,
  clock: ViewerClock,
  endedWord: "ended" | "expired"
): string | null {
  const daysLeft = daysUntil(endsAt, clock);
  if (daysLeft !== null) {
    if (endedWord === "expired") return null;
    return daysLeft === 0 ? "ends today" : `${dayCount(daysLeft)} left`;
  }

  const daysAgo = calendarDaysBetween(endsAt, clock.now, clock.timezone);
  return daysAgo === 0 ? `${endedWord} today` : `${endedWord} ${dayCount(daysAgo)} ago`;
}

function dayCount(days: number): string {
  return days === 1 ? "1 day" : `${days} days`;
}
