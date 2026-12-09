import { describe, expect, test } from "vitest";

import { formatWithPattern } from "@/shared/utils/date";

import type { LicenseInfo } from "@/entities/license/domain/model/license";

import {
  generateEndedEvaluation,
  generateEvaluation,
  generateLicensed,
  generateLicenseInfo,
} from "../../../../../tests/fake/license";
import {
  licensePeriod,
  licenseStateTag,
  licenseStatusBadge,
  type ViewerClock,
} from "./license-status";

// The fakes end the evaluation at this instant: 31 December, in every time zone used below.
const ENDS_AT = "2026-12-31T09:30:00Z";
const ONE_DAY_MS = 24 * 60 * 60 * 1000;

function formatDayIn(timezone: string | null) {
  return (date: string) => formatWithPattern(date, { pattern: "yyyy-MM-dd", timezone });
}

function clockAt(now: string, timezone: string | null = "UTC"): ViewerClock {
  return { now: new Date(now), timezone };
}

function periodOf(license: LicenseInfo, clock = clockAt("2026-12-04T09:30:00Z")) {
  return licensePeriod(license, formatDayIn(clock.timezone), clock);
}

function timingOf(license: LicenseInfo, clock: ViewerClock) {
  return periodOf(license, clock)?.end?.timing;
}

describe("licenseStatusBadge", () => {
  test("gives the days left while the license is valid, counted in calendar days", () => {
    expect(licenseStatusBadge(generateEvaluation(), clockAt("2026-12-04T09:30:00Z"))).toEqual({
      label: "27 days left",
      tone: "neutral",
    });
  });

  test.each([
    { now: "2026-12-30T23:59:59Z", label: "1 day left" },
    { now: "2026-12-31T00:00:01Z", label: "Ends today" },
    { now: "2026-12-31T09:29:59Z", label: "Ends today" },
  ])("gives $label at $now in UTC", ({ now, label }) => {
    expect(licenseStatusBadge(generateEvaluation(), clockAt(now))?.label).toBe(label);
  });

  test("gives no badge once the viewer's clock reaches the end of a valid license", () => {
    expect(licenseStatusBadge(generateEvaluation(), clockAt(ENDS_AT))).toBeNull();
  });

  test("gives no badge for a valid license without an end date", () => {
    expect(licenseStatusBadge(generateLicensed(), clockAt(ENDS_AT))).toBeNull();
  });

  test("gives a warning badge that says the evaluation expired, whatever the label of the API", () => {
    expect(licenseStatusBadge(generateEndedEvaluation(), clockAt("2027-01-04T09:30:00Z"))).toEqual({
      label: "Evaluation expired",
      tone: "warning",
    });
  });

  test("gives a warning badge with the label of the situation when another license is not valid", () => {
    expect(
      licenseStatusBadge(
        generateLicenseInfo({
          status: "invalid",
          kind: "license_expired",
          label: "License expired",
          starts_at: "2026-12-01T09:30:00Z",
          ends_at: ENDS_AT,
        }),
        clockAt(ENDS_AT)
      )
    ).toEqual({
      label: "License expired",
      tone: "warning",
    });
  });

  test("gives a warning badge with a generic text when the API returns no label", () => {
    expect(
      licenseStatusBadge(generateLicenseInfo({ status: "invalid", label: null }), clockAt(ENDS_AT))
        ?.label
    ).toBe("Not valid");
  });

  test.each(["not_required", "unknown"] as const)("gives no badge for the status %s", (status) => {
    const license = generateLicenseInfo({ status, ends_at: ENDS_AT });

    expect(licenseStatusBadge(license, clockAt("2026-12-30T09:30:00Z"))).toBeNull();
  });
});

describe("licenseStateTag", () => {
  test.each([
    { license: generateEvaluation(), label: "Evaluation", tone: "success" },
    { license: generateEndedEvaluation(), label: "Evaluation expired", tone: "warning" },
    { license: generateLicensed(), label: "Licensed", tone: "success" },
    { license: generateLicenseInfo(), label: "Not required", tone: "neutral" },
    {
      license: generateLicenseInfo({ status: "unknown" }),
      label: "Could not be determined",
      tone: "neutral",
    },
  ])("names the situation $label with the tone $tone", ({ license, label, tone }) => {
    expect(licenseStateTag(license)).toMatchObject({ label, tone });
  });

  test.each([
    { status: "valid", text: "Valid" },
    { status: "invalid", text: "Not valid" },
    { status: "unknown", text: "Could not be determined" },
  ] as const)(
    "shows $text for the status $status when the API returns no label",
    ({ status, text }) => {
      expect(licenseStateTag(generateLicenseInfo({ status, label: null })).label).toBe(text);
    }
  );

  test("says that an evaluation runs every feature", () => {
    expect(licenseStateTag(generateEvaluation()).note).toBe(
      "During the evaluation period, you can run Infrahub Enterprise with all its features."
    );
  });

  test.each([
    { case: "an ended evaluation", license: generateEndedEvaluation() },
    {
      case: "an evaluation the API names evaluation but reports not valid",
      license: generateEvaluation({ status: "invalid" }),
    },
  ])(
    "says that Infrahub keeps running after $case, but production use needs a license",
    ({ license }) => {
      expect(licenseStateTag(license)).toMatchObject({
        label: "Evaluation expired",
        note: "Infrahub continues to run after the evaluation expires, but using it in a production environment requires a license from OpsMill.",
      });
    }
  );

  test.each([
    { case: "a license", license: generateLicensed() },
    {
      case: "another license that is not valid",
      license: generateLicenseInfo({
        status: "invalid",
        kind: "license_expired",
        label: "License expired",
        starts_at: "2026-12-01T09:30:00Z",
        ends_at: ENDS_AT,
      }),
    },
    { case: "no kind", license: generateLicenseInfo({ status: "unknown" }) },
    { case: "a kind this build does not know", license: generateLicensed({ kind: "suspended" }) },
    {
      case: "a kind named like an object property",
      license: generateLicensed({ kind: "constructor" }),
    },
  ])("gives no note for $case", ({ license }) => {
    expect(licenseStateTag(license).note).toBeNull();
  });
});

describe("licensePeriod", () => {
  test("gives the dates, the days left and the time passed while the end is ahead", () => {
    expect(periodOf(generateEvaluation(), clockAt("2026-12-04T09:30:00Z"))).toEqual({
      start: "2026-12-01",
      end: { day: "2026-12-31", timing: "27 days left" },
      progress: { elapsedMs: 3 * ONE_DAY_MS, lengthMs: 30 * ONE_DAY_MS },
    });
  });

  test("gives the days since the end and the whole period once the end has passed", () => {
    expect(periodOf(generateEndedEvaluation(), clockAt("2027-01-04T09:30:00Z"))).toEqual({
      start: "2026-12-01",
      end: { day: "2026-12-31", timing: "expired 4 days ago" },
      progress: { elapsedMs: 30 * ONE_DAY_MS, lengthMs: 30 * ONE_DAY_MS },
    });
  });

  test("counts no time passed while the viewer's clock is before the start", () => {
    expect(periodOf(generateEvaluation(), clockAt("2026-11-30T09:30:00Z"))?.progress).toEqual({
      elapsedMs: 0,
      lengthMs: 30 * ONE_DAY_MS,
    });
  });

  test("gives the end date without the time passed when the API returns no start date", () => {
    expect(periodOf(generateEvaluation({ starts_at: null }))).toEqual({
      start: null,
      end: { day: "2026-12-31", timing: "27 days left" },
      progress: null,
    });
  });

  test("gives the start date alone when the API returns no end date", () => {
    expect(periodOf(generateEvaluation({ ends_at: null }))).toEqual({
      start: "2026-12-01",
      end: null,
      progress: null,
    });
  });

  test("gives no period when the API returns no date", () => {
    expect(periodOf(generateLicensed())).toBeNull();
  });

  // 09:30 UTC on 31 December is 22:30 that day in Auckland (UTC+13) and 01:30 in Los Angeles (UTC-8).
  test.each([
    { timezone: "UTC", now: "2026-12-30T23:59:59Z", timing: "1 day left" },
    { timezone: "UTC", now: "2026-12-31T00:00:01Z", timing: "ends today" },
    { timezone: "UTC", now: "2026-12-31T09:30:00Z", timing: "ended today" },
    { timezone: "UTC", now: "2026-12-31T23:59:59Z", timing: "ended today" },
    { timezone: "UTC", now: "2027-01-01T00:00:01Z", timing: "ended 1 day ago" },
    { timezone: "Pacific/Auckland", now: "2026-12-30T10:59:59Z", timing: "1 day left" },
    { timezone: "Pacific/Auckland", now: "2026-12-30T11:00:01Z", timing: "ends today" },
    { timezone: "Pacific/Auckland", now: "2026-12-31T10:59:59Z", timing: "ended today" },
    { timezone: "Pacific/Auckland", now: "2026-12-31T11:00:01Z", timing: "ended 1 day ago" },
    { timezone: "America/Los_Angeles", now: "2026-12-31T07:59:59Z", timing: "1 day left" },
    { timezone: "America/Los_Angeles", now: "2026-12-31T08:00:01Z", timing: "ends today" },
    { timezone: "America/Los_Angeles", now: "2027-01-01T07:59:59Z", timing: "ended today" },
    { timezone: "America/Los_Angeles", now: "2027-01-01T08:00:01Z", timing: "ended 1 day ago" },
  ])("shows $timing at $now in $timezone", ({ timezone, now, timing }) => {
    expect(timingOf(generateEvaluation(), clockAt(now, timezone))).toBe(timing);
  });

  test("counts the calendar days, not the 24-hour periods, since the end", () => {
    // 23 hours and 30 minutes after the end, but on the next calendar day in UTC.
    expect(
      timingOf(
        generateLicenseInfo({
          status: "invalid",
          kind: "license_expired",
          label: "License expired",
          starts_at: "2026-12-01T09:30:00Z",
          ends_at: ENDS_AT,
        }),
        clockAt("2027-01-01T09:00:00Z")
      )
    ).toBe("ended 1 day ago");
  });

  test("says expired today when the viewer's time zone puts the end of an evaluation and now on the same day", () => {
    // Pacific/Marquesas is UTC-9:30, so the end is at 00:00 and now at 23:30, both on 31 December.
    expect(
      timingOf(generateEndedEvaluation(), clockAt("2027-01-01T09:00:00Z", "Pacific/Marquesas"))
    ).toBe("expired today");
  });

  // New York moves its clocks forward an hour at 02:00 on 8 March 2026, so that day has 23 hours.
  test.each([
    {
      case: "1 second before midnight on the day before the change",
      endsAt: "2026-03-09T04:00:00Z",
      now: "2026-03-08T04:59:59Z",
      timing: "2 days left",
    },
    {
      case: "at midnight on the day of the change",
      endsAt: "2026-03-09T04:00:00Z",
      now: "2026-03-08T05:00:00Z",
      timing: "1 day left",
    },
    {
      case: "1 second before midnight after the change",
      endsAt: "2026-03-08T05:00:00Z",
      now: "2026-03-09T03:59:59Z",
      timing: "ended today",
    },
    {
      case: "1 second after midnight after the change, 23 hours after the end",
      endsAt: "2026-03-08T05:00:00Z",
      now: "2026-03-09T04:00:01Z",
      timing: "ended 1 day ago",
    },
  ])("counts across a daylight saving change $case", ({ endsAt, now, timing }) => {
    const license = generateEvaluation({ ends_at: endsAt });

    expect(timingOf(license, clockAt(now, "America/New_York"))).toBe(timing);
  });
});
