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
  return license.status !== "not_required";
}

/** Returns the badge next to the license status entry, or `null` when nothing needs attention. */
export function licenseStatusBadge(license: LicenseInfo, now: Date): LicenseStatusBadge | null {
  switch (license.status) {
    case "valid": {
      const daysLeft = license.ends_at === null ? null : daysUntil(license.ends_at, now);
      return daysLeft === null ? null : { label: `${dayCount(daysLeft)} left`, tone: "neutral" };
    }
    case "invalid":
      return { label: statusText(license), tone: "warning" };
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
    { label: LICENSE_STATUS_TEXT.status, value: statusText(license) },
  ];

  if (license.starts_at !== null) {
    rows.push({ label: LICENSE_STATUS_TEXT.startDate, value: formatDay(license.starts_at) });
  }
  if (license.ends_at !== null) {
    rows.push({
      label: LICENSE_STATUS_TEXT.endDate,
      value: endValue(license.ends_at, formatDay, now),
    });
  }

  rows.push({ label: LICENSE_STATUS_TEXT.deploymentId, value: deploymentId, isCopyable: true });
  return rows;
}

function statusText({ label, status }: LicenseInfo): string {
  return label ?? STATUS_TEXT[status];
}

function endValue(endsAt: string, formatDay: FormatDay, now: Date): string {
  const daysLeft = daysUntil(endsAt, now);
  if (daysLeft !== null) {
    return `${formatDay(endsAt)} (${dayCount(daysLeft)} left)`;
  }

  const daysAgo = daysSince(endsAt, now);
  const timing = daysAgo === 0 ? "ended today" : `ended ${dayCount(daysAgo)} ago`;
  return `${formatDay(endsAt)} (${timing})`;
}

/** Whole days until `endsAt`, rounded up, or `null` once `endsAt` has passed. */
function daysUntil(endsAt: string, now: Date): number | null {
  const remainingMs = new Date(endsAt).getTime() - now.getTime();
  return remainingMs > 0 ? Math.ceil(remainingMs / ONE_DAY_MS) : null;
}

/** Whole days since `endsAt`, rounded down. */
function daysSince(endsAt: string, now: Date): number {
  const elapsedMs = now.getTime() - new Date(endsAt).getTime();
  return Math.floor(elapsedMs / ONE_DAY_MS);
}

function dayCount(days: number): string {
  return days === 1 ? "1 day" : `${days} days`;
}
