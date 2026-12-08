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
  licenseStatusBadge,
  licenseStatusRows,
  showsLicenseStatus,
  type ViewerClock,
} from "./license-status";

// The fakes end the evaluation at this instant: 31 December, in every time zone used below.
const ENDS_AT = "2026-12-31T09:30:00Z";

function formatDayIn(timezone: string | null) {
  return (date: string) => formatWithPattern(date, { pattern: "yyyy-MM-dd", timezone });
}

function clockAt(now: string, timezone: string | null = "UTC"): ViewerClock {
  return { now: new Date(now), timezone };
}

function rowsOf(license: LicenseInfo, clock = clockAt("2026-12-04T09:30:00Z")) {
  return licenseStatusRows(
    { license, edition: "Enterprise", deploymentId: "deployment-1" },
    formatDayIn(clock.timezone),
    clock
  );
}

function endRowOf(license: LicenseInfo, clock: ViewerClock) {
  return rowsOf(license, clock).find((row) => row.label === "End date")?.value;
}

describe("showsLicenseStatus", () => {
  test("hides the license status when the deployment needs no license", () => {
    expect(showsLicenseStatus(generateLicenseInfo({ status: "not_required" }))).toBe(false);
  });

  test.each(["valid", "invalid", "unknown"] as const)(
    "shows the license status for the status %s",
    (status) => {
      expect(showsLicenseStatus(generateLicenseInfo({ status }))).toBe(true);
    }
  );
});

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

  test("gives a warning badge with the label of the situation when the license is not valid", () => {
    expect(licenseStatusBadge(generateEndedEvaluation(), clockAt("2027-01-04T09:30:00Z"))).toEqual({
      label: "Evaluation ended",
      tone: "warning",
    });
  });

  test("gives a warning badge with a generic text when the API returns no label", () => {
    expect(
      licenseStatusBadge(generateEndedEvaluation({ label: null }), clockAt(ENDS_AT))?.label
    ).toBe("Not valid");
  });

  test.each(["not_required", "unknown"] as const)("gives no badge for the status %s", (status) => {
    const license = generateLicenseInfo({ status, ends_at: ENDS_AT });

    expect(licenseStatusBadge(license, clockAt("2026-12-30T09:30:00Z"))).toBeNull();
  });
});

describe("licenseStatusRows", () => {
  test("lists the dates, with the days left on the end date, while the end is ahead", () => {
    expect(rowsOf(generateEvaluation(), clockAt("2026-12-04T09:30:00Z"))).toEqual([
      { label: "Edition", value: "Enterprise" },
      { label: "Status", value: "Evaluation" },
      { label: "Start date", value: "2026-12-01" },
      { label: "End date", value: "2026-12-31 (27 days left)" },
      { label: "Deployment ID", value: "deployment-1", isCopyable: true },
    ]);
  });

  test("lists the dates, with the days since the end, once the end has passed", () => {
    expect(rowsOf(generateEndedEvaluation(), clockAt("2027-01-01T09:00:00Z"))).toEqual([
      { label: "Edition", value: "Enterprise" },
      { label: "Status", value: "Evaluation ended" },
      { label: "Start date", value: "2026-12-01" },
      { label: "End date", value: "2026-12-31 (ended 1 day ago)" },
      { label: "Deployment ID", value: "deployment-1", isCopyable: true },
    ]);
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
    expect(endRowOf(generateEvaluation(), clockAt(now, timezone))).toBe(`2026-12-31 (${timing})`);
  });

  test("counts the calendar days, not the 24-hour periods, since the end", () => {
    // 23 hours and 30 minutes after the end, but on the next calendar day in UTC.
    expect(endRowOf(generateEndedEvaluation(), clockAt("2027-01-01T09:00:00Z"))).toBe(
      "2026-12-31 (ended 1 day ago)"
    );
  });

  test("says ended today when the viewer's time zone puts the end and now on the same day", () => {
    // Pacific/Marquesas is UTC-9:30, so the end is at 00:00 and now at 23:30, both on 31 December.
    expect(
      endRowOf(generateEndedEvaluation(), clockAt("2027-01-01T09:00:00Z", "Pacific/Marquesas"))
    ).toBe("2026-12-31 (ended today)");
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
    const clock = clockAt(now, "America/New_York");

    expect(endRowOf(license, clock)).toBe(`${formatDayIn(clock.timezone)(endsAt)} (${timing})`);
  });

  test("lists no date row when the API returns none", () => {
    expect(rowsOf(generateLicensed())).toEqual([
      { label: "Edition", value: "Enterprise" },
      { label: "Status", value: "Licensed" },
      { label: "Deployment ID", value: "deployment-1", isCopyable: true },
    ]);
  });

  test.each([
    { status: "valid", text: "Valid" },
    { status: "invalid", text: "Not valid" },
    { status: "unknown", text: "Could not be determined" },
  ] as const)(
    "shows $text for the status $status when the API returns no label",
    ({ status, text }) => {
      const statusRow = rowsOf(generateLicenseInfo({ status, label: null })).find(
        (row) => row.label === "Status"
      );

      expect(statusRow?.value).toBe(text);
    }
  );
});
