import type { LicenseInfo } from "@/entities/license/domain/model/license";

// The texts wait for a product and legal review, so every label and value of the license status entry and dialog lives here.
export const LICENSE_STATUS_TEXT = {
  menuEntry: "License status",
  dialogTitle: "License",
  edition: "Edition",
  state: "State",
  evaluationStart: "Evaluation start",
  evaluationEnd: "Evaluation end",
  daysLeft: "Days left",
  daysSinceEnd: "Days since the end",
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
export function licenseStatusBadge(license: LicenseInfo): LicenseStatusBadge | null {
  switch (license.state) {
    case "evaluation":
      return license.days_remaining === null
        ? null
        : { label: `${dayCount(license.days_remaining)} left`, tone: "neutral" };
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

/** Returns the rows of the license dialog, with a date or day row only when the API returns that value. */
export function licenseStatusRows(
  { license, edition, deploymentId }: LicenseStatusSource,
  formatDay: FormatDay
): LicenseStatusRow[] {
  const rows: LicenseStatusRow[] = [
    { label: LICENSE_STATUS_TEXT.edition, value: edition },
    { label: LICENSE_STATUS_TEXT.state, value: stateText(license.state) },
  ];

  if (license.starts_at !== null) {
    rows.push({ label: LICENSE_STATUS_TEXT.evaluationStart, value: formatDay(license.starts_at) });
  }
  if (license.ends_at !== null) {
    rows.push({ label: LICENSE_STATUS_TEXT.evaluationEnd, value: formatDay(license.ends_at) });
  }
  if (license.days_remaining !== null) {
    rows.push({ label: LICENSE_STATUS_TEXT.daysLeft, value: dayCount(license.days_remaining) });
  }
  if (license.days_since_end !== null) {
    rows.push({ label: LICENSE_STATUS_TEXT.daysSinceEnd, value: dayCount(license.days_since_end) });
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

function dayCount(days: number): string {
  return days === 1 ? "1 day" : `${days} days`;
}
