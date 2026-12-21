import type { LicenseInfo } from "@/entities/license/domain/model/license";

const ENDS_AT_PLACEHOLDER = "{ends_at}";

export interface LicenseNotice {
  message: string;
  link: { label: string; href: string } | null;
  tone: "warning" | "danger";
}

type FormatDay = (date: string) => string;

/**
 * Returns the notice the license banner shows, or `null` when the API asks for no banner.
 * The placeholder `{ends_at}` in the message becomes the end date, formatted by `formatDay`.
 */
export function licenseNotice(license: LicenseInfo, formatDay: FormatDay): LicenseNotice | null {
  const { audience, message, link } = license.banner;
  if (audience === "none" || message === null) {
    return null;
  }

  const tone = license.status === "invalid" ? "danger" : "warning";
  if (!message.includes(ENDS_AT_PLACEHOLDER)) {
    return { message, link, tone };
  }

  // A message that names an end date the API does not return cannot be shown as written.
  if (license.ends_at === null) {
    return null;
  }

  return {
    message: message.replaceAll(ENDS_AT_PLACEHOLDER, formatDay(license.ends_at)),
    link,
    tone,
  };
}
