import { describe, expect, test } from "vitest";

import type { LicenseInfo } from "@/entities/license/domain/model/license";

import { generateEndedEvaluation, generateLicenseInfo } from "../../../../../tests/fake/license";
import { licenseNotice } from "./license-banner";

const formatDay = (date: string) => date.slice(0, 10);

describe("licenseNotice", () => {
  test("says when the evaluation ended, that a license is needed and how to contact OpsMill", () => {
    // GIVEN
    const license = generateEndedEvaluation({ ends_at: "2026-12-31T09:30:00Z" });

    // WHEN
    const notice = licenseNotice(license, formatDay);

    // THEN
    expect(notice).toEqual({
      message:
        "Your Infrahub Enterprise evaluation ended on 2026-12-31. Continued use requires a license from OpsMill.",
      contactPrompt: "Contact OpsMill at",
      contact: { label: "contact@opsmill.com", href: "mailto:contact@opsmill.com" },
    });
  });

  test("leaves the date out when the API returns no end of the evaluation", () => {
    // GIVEN
    const license = generateEndedEvaluation({ ends_at: null });

    // WHEN
    const notice = licenseNotice(license, formatDay);

    // THEN
    expect(notice?.message).toBe(
      "Your Infrahub Enterprise evaluation has ended. Continued use requires a license from OpsMill."
    );
  });

  test("returns no notice when the API asks for no banner, whatever the state", () => {
    // GIVEN
    const license = generateEndedEvaluation({ banner: { audience: "none", dismissible: false } });

    // WHEN
    const notice = licenseNotice(license, formatDay);

    // THEN
    expect(notice).toBeNull();
  });

  test("returns no notice for a state this build does not know, even when the API asks for a banner", () => {
    // GIVEN
    const license = generateLicenseInfo({
      state: "license_missing" as LicenseInfo["state"],
      banner: { audience: "all_users", dismissible: false },
    });

    // WHEN
    const notice = licenseNotice(license, formatDay);

    // THEN
    expect(notice).toBeNull();
  });

  test.each<Partial<LicenseInfo>>([
    { state: "not_required" },
    { state: "agreement_accepted", accepted: "yes" },
    {
      state: "evaluation",
      accepted: "eval",
      starts_at: "2026-12-01T09:30:00Z",
      ends_at: "2026-12-31T09:30:00Z",
      days_remaining: 12,
    },
    { state: "unknown" },
  ])("returns no notice for the state $state, even when the API asks for a banner", (overrides) => {
    // GIVEN
    const license = generateLicenseInfo({
      ...overrides,
      banner: { audience: "all_users", dismissible: false },
    });

    // WHEN
    const notice = licenseNotice(license, formatDay);

    // THEN
    expect(notice).toBeNull();
  });
});
