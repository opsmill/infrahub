import { describe, expect, test } from "vitest";

import {
  CONTACT_LINK,
  generateEndedEvaluation,
  generateLicenseInfo,
} from "../../../../../tests/fake/license";
import { licenseNotice } from "./license-banner";

const formatDay = (date: string) => date.slice(0, 10);

describe("licenseNotice", () => {
  test("puts the end date in place of the placeholder and keeps the link", () => {
    // GIVEN
    const license = generateEndedEvaluation({ ends_at: "2026-12-31T09:30:00Z" });

    // WHEN
    const notice = licenseNotice(license, formatDay);

    // THEN
    expect(notice).toEqual({
      message: "The evaluation ended on 2026-12-31. A license is required.",
      link: CONTACT_LINK,
      tone: "danger",
    });
  });

  test("puts the end date in place of every placeholder", () => {
    // GIVEN
    const license = generateEndedEvaluation({
      banner: { audience: "all_users", message: "{ends_at} and {ends_at}", link: null },
    });

    // WHEN
    const notice = licenseNotice(license, formatDay);

    // THEN
    expect(notice?.message).toBe("2026-12-31 and 2026-12-31");
  });

  test("shows a message without a placeholder as written, even without an end date", () => {
    // GIVEN
    const license = generateLicenseInfo({
      status: "unknown",
      banner: { audience: "all_users", message: "The license could not be read.", link: null },
    });

    // WHEN
    const notice = licenseNotice(license, formatDay);

    // THEN
    expect(notice).toEqual({
      message: "The license could not be read.",
      link: null,
      tone: "warning",
    });
  });

  test("returns no notice when the message names an end date the API does not return", () => {
    // GIVEN
    const license = generateEndedEvaluation({ ends_at: null });

    // WHEN
    const notice = licenseNotice(license, formatDay);

    // THEN
    expect(notice).toBeNull();
  });

  test("returns no notice when the API asks for no banner, whatever the message", () => {
    // GIVEN
    const ended = generateEndedEvaluation();
    const license = { ...ended, banner: { ...ended.banner, audience: "none" as const } };

    // WHEN
    const notice = licenseNotice(license, formatDay);

    // THEN
    expect(notice).toBeNull();
  });

  test("returns no notice when the API returns no message", () => {
    // GIVEN
    const license = generateEndedEvaluation({
      banner: { audience: "all_users", message: null, link: CONTACT_LINK },
    });

    // WHEN
    const notice = licenseNotice(license, formatDay);

    // THEN
    expect(notice).toBeNull();
  });
});
