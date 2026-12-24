import type { LicenseInfo } from "@/entities/license/domain/model/license";

// The wording stands in for what a license service returns.
export const ENDED_MESSAGE = "The evaluation ended on {ends_at}. A license is required.";
export const CONTACT_LINK = { label: "Contact sales", href: "https://example.com/contact" };

export const generateLicenseInfo = (overrides?: Partial<LicenseInfo>): LicenseInfo => {
  return {
    status: "not_required",
    kind: null,
    label: null,
    starts_at: null,
    ends_at: null,
    banner: { audience: "none", message: null, link: null },
    ...overrides,
  };
};

export const generateEndedEvaluation = (overrides?: Partial<LicenseInfo>): LicenseInfo => {
  return generateLicenseInfo({
    status: "invalid",
    kind: "evaluation_ended",
    label: "Evaluation ended",
    starts_at: "2026-12-01T09:30:00Z",
    ends_at: "2026-12-31T09:30:00Z",
    banner: { audience: "all_users", message: ENDED_MESSAGE, link: CONTACT_LINK },
    ...overrides,
  });
};

export const generateEvaluation = (overrides?: Partial<LicenseInfo>): LicenseInfo => {
  return generateLicenseInfo({
    status: "valid",
    kind: "evaluation",
    label: "Evaluation",
    starts_at: "2026-12-01T09:30:00Z",
    ends_at: "2026-12-31T09:30:00Z",
    ...overrides,
  });
};

export const generateLicensed = (overrides?: Partial<LicenseInfo>): LicenseInfo => {
  return generateLicenseInfo({
    status: "valid",
    kind: "licensed",
    label: "Licensed",
    ...overrides,
  });
};
