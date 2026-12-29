import type { LicenseInfo } from "@/entities/license/domain/model/license";

const STATUSES: readonly LicenseInfo["status"][] = ["not_required", "valid", "invalid", "unknown"];

// The link comes from the license service, so only web addresses, local paths and mail addresses are followed.
const FOLLOWED_LINK = /^(https?:|mailto:|\/(?![/\\]))/i;

const NO_BANNER: LicenseInfo["banner"] = { audience: "none", message: null, link: null };

/**
 * Returns the license of `/api/info`, or `null` when it is missing or is not an object with a status.
 * A field that does not match the contract is read as absent, and a status this build does not know as `unknown`.
 */
export function readLicense(value: unknown): LicenseInfo | null {
  if (!isRecord(value) || typeof value.status !== "string") {
    return null;
  }

  return {
    status: STATUSES.find((status) => status === value.status) ?? "unknown",
    kind: textOrNull(value.kind),
    label: textOrNull(value.label),
    starts_at: dateOrNull(value.starts_at),
    ends_at: dateOrNull(value.ends_at),
    banner: readBanner(value.banner),
  };
}

// An audience this build does not know may be narrower than all users, so it shows no banner.
function readBanner(value: unknown): LicenseInfo["banner"] {
  if (!isRecord(value) || value.audience !== "all_users") {
    return NO_BANNER;
  }

  return { audience: "all_users", message: textOrNull(value.message), link: readLink(value.link) };
}

function readLink(value: unknown): LicenseInfo["banner"]["link"] {
  if (!isRecord(value)) {
    return null;
  }

  const label = textOrNull(value.label);
  const href = textOrNull(value.href)?.trim() ?? null;
  return label !== null && href !== null && FOLLOWED_LINK.test(href) && !/[\t\n\r]/.test(href)
    ? { label, href }
    : null;
}

function textOrNull(value: unknown): string | null {
  return typeof value === "string" && value.trim() !== "" ? value : null;
}

function dateOrNull(value: unknown): string | null {
  return typeof value === "string" && !Number.isNaN(Date.parse(value)) ? value : null;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}
