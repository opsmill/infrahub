import type { LicenseInfo } from "@/entities/license/domain/model/license";

export const generateLicenseInfo = (overrides?: Partial<LicenseInfo>): LicenseInfo => {
  return {
    state: "not_required",
    accepted: null,
    starts_at: null,
    ends_at: null,
    days_remaining: null,
    days_since_end: null,
    banner: { audience: "none", dismissible: false },
    ...overrides,
  };
};

export const generateEndedEvaluation = (overrides?: Partial<LicenseInfo>): LicenseInfo => {
  return generateLicenseInfo({
    state: "evaluation_ended",
    accepted: "eval",
    starts_at: "2026-12-01T09:30:00Z",
    ends_at: "2026-12-31T09:30:00Z",
    days_since_end: 4,
    banner: { audience: "all_users", dismissible: false },
    ...overrides,
  });
};

export const generateEvaluation = (overrides?: Partial<LicenseInfo>): LicenseInfo => {
  return generateLicenseInfo({
    state: "evaluation",
    accepted: "eval",
    starts_at: "2026-12-01T09:30:00Z",
    ends_at: "2026-12-31T09:30:00Z",
    days_remaining: 27,
    ...overrides,
  });
};

export const generateLicensed = (overrides?: Partial<LicenseInfo>): LicenseInfo => {
  return generateLicenseInfo({ state: "licensed", accepted: "yes", ...overrides });
};
