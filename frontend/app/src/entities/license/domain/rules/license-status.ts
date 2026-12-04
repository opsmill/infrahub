import type { LicenseInfo } from "@/entities/license/domain/model/license";

// The texts wait for a product and legal review, so every label and value of the license status entry and dialog lives here.
export const LICENSE_STATUS_TEXT = {
  menuEntry: "License status",
  dialogTitle: "License",
  edition: "Edition",
  state: "State",
  evaluationStart: "Evaluation start",
  evaluationEnd: "Evaluation end",
  deploymentId: "Deployment ID",
} as const;

const STATE_TEXT = {
  notRequired: "Not required",
  evaluation: "Evaluation",
  evaluationEnded: "Evaluation ended",
  licensed: "Licensed",
  unknown: "Could not be determined",
} as const;

const ENDED_BADGE = "Ended";

const ONE_DAY_MS = 24 * 60 * 60 * 1000;

type FormatDay = (date: string) => string;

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
  return license.state !== "not_required";
}

/** Returns the badge next to the license status entry, or `null` when nothing needs attention. */
export function licenseStatusBadge(license: LicenseInfo, now: Date): LicenseStatusBadge | null {
  switch (license.state) {
    case "evaluation": {
      const daysLeft = license.ends_at === null ? null : daysUntil(license.ends_at, now);
      return daysLeft === null ? null : { label: `${dayCount(daysLeft)} left`, tone: "neutral" };
    }
    case "evaluation_ended":
      return { label: ENDED_BADGE, tone: "warning" };
    case "not_required":
    case "licensed":
    case "unknown":
    // A tab left open across an upgrade can receive a state this build does not know.
    default:
      return null;
  }
}

/**
 * Returns the rows of the license dialog, with a date row only when the API returns that date.
 * The days left or since the end are counted from `now`, the viewer's clock.
 */
export function licenseStatusRows(
  { license, edition, deploymentId }: LicenseStatusSource,
  formatDay: FormatDay,
  now: Date
): LicenseStatusRow[] {
  const rows: LicenseStatusRow[] = [
    { label: LICENSE_STATUS_TEXT.edition, value: edition },
    { label: LICENSE_STATUS_TEXT.state, value: stateText(license.state) },
  ];

  if (license.starts_at !== null) {
    rows.push({ label: LICENSE_STATUS_TEXT.evaluationStart, value: formatDay(license.starts_at) });
  }
  if (license.ends_at !== null) {
    rows.push({
      label: LICENSE_STATUS_TEXT.evaluationEnd,
      value: endValue(license, license.ends_at, formatDay, now),
    });
  }

  rows.push({ label: LICENSE_STATUS_TEXT.deploymentId, value: deploymentId, isCopyable: true });
  return rows;
}

function stateText(state: LicenseInfo["state"]): string {
  switch (state) {
    case "not_required":
      return STATE_TEXT.notRequired;
    case "evaluation":
      return STATE_TEXT.evaluation;
    case "evaluation_ended":
      return STATE_TEXT.evaluationEnded;
    case "licensed":
      return STATE_TEXT.licensed;
    case "unknown":
    default:
      return STATE_TEXT.unknown;
  }
}

function endValue({ state }: LicenseInfo, endsAt: string, formatDay: FormatDay, now: Date): string {
  const day = formatDay(endsAt);
  const timing = endTiming(state, endsAt, now);
  return timing === null ? day : `${day} (${timing})`;
}

// The state says whether the evaluation has ended, so a viewer clock that disagrees changes only the count.
function endTiming(state: LicenseInfo["state"], endsAt: string, now: Date): string | null {
  switch (state) {
    case "evaluation": {
      const daysLeft = daysUntil(endsAt, now);
      return daysLeft === null ? null : `${dayCount(daysLeft)} left`;
    }
    case "evaluation_ended": {
      const daysAgo = daysSince(endsAt, now);
      return daysAgo === 0 ? "ended today" : `ended ${dayCount(daysAgo)} ago`;
    }
    default:
      return null;
  }
}

/** Whole days until `endsAt`, rounded up, or `null` once `endsAt` has passed. */
function daysUntil(endsAt: string, now: Date): number | null {
  const remainingMs = new Date(endsAt).getTime() - now.getTime();
  return remainingMs > 0 ? Math.ceil(remainingMs / ONE_DAY_MS) : null;
}

/** Whole days since `endsAt`, rounded down, and 0 while the viewer's clock is still before it. */
function daysSince(endsAt: string, now: Date): number {
  const elapsedMs = now.getTime() - new Date(endsAt).getTime();
  return Math.max(0, Math.floor(elapsedMs / ONE_DAY_MS));
}

function dayCount(days: number): string {
  return days === 1 ? "1 day" : `${days} days`;
}
