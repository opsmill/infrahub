import type { LicenseInfo } from "@/entities/license/domain/model/license";

// The wording and the contact wait for a legal review, so the sentences of the notice and the contact address live here.
const LICENSE_NEEDED = "Continued use requires a license from OpsMill.";
const CONTACT_PROMPT = "Contact OpsMill at";
const LICENSE_CONTACT = {
  label: "contact@opsmill.com",
  href: "mailto:contact@opsmill.com",
} as const;

interface LicenseNotice {
  message: string;
  contactPrompt: string;
  contact: { label: string; href: string };
}

type FormatDay = (date: string) => string;

/** Returns the notice the license banner shows, or `null` when the API asks for no banner or the state has no text. */
export function licenseNotice(license: LicenseInfo, formatDay: FormatDay): LicenseNotice | null {
  if (license.banner.audience === "none") {
    return null;
  }

  const message = stateMessage(license, formatDay);
  if (message === null) {
    return null;
  }

  return { message, contactPrompt: CONTACT_PROMPT, contact: LICENSE_CONTACT };
}

function stateMessage({ state, ends_at }: LicenseInfo, formatDay: FormatDay): string | null {
  switch (state) {
    case "evaluation_ended":
      return ends_at === null
        ? `Your Infrahub Enterprise evaluation has ended. ${LICENSE_NEEDED}`
        : `Your Infrahub Enterprise evaluation ended on ${formatDay(ends_at)}. ${LICENSE_NEEDED}`;
    case "not_required":
    case "agreement_accepted":
    case "evaluation":
    case "unknown":
    // A tab left open across an upgrade can receive a state this build does not know.
    default:
      return null;
  }
}
