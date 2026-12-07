import { describe, expect, test } from "vitest";

import type { LicenseInfo } from "@/entities/license/domain/model/license";

import {
  generateEndedEvaluation,
  generateEvaluation,
  generateLicensed,
  generateLicenseInfo,
} from "../../../../../tests/fake/license";
import { licenseStatusBadge, licenseStatusRows, showsLicenseStatus } from "./license-status";

const formatDay = (date: string) => date.slice(0, 10);

// The fakes end the evaluation at this instant.
const ENDS_AT = Date.parse("2026-12-31T09:30:00Z");
const ONE_DAY_MS = 24 * 60 * 60 * 1000;

function at(offsetMs: number) {
  return new Date(ENDS_AT + offsetMs);
}

function rowsOf(license: LicenseInfo, now = at(-27 * ONE_DAY_MS)) {
  return licenseStatusRows(
    { license, edition: "Enterprise", deploymentId: "deployment-1" },
    formatDay,
    now
  );
}

function rowOf(license: LicenseInfo, label: string, now?: Date) {
  return rowsOf(license, now).find((row) => row.label === label)?.value;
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
  test("gives the days left while the license is valid, counted from the viewer's clock", () => {
    expect(licenseStatusBadge(generateEvaluation(), at(-27 * ONE_DAY_MS))).toEqual({
      label: "27 days left",
      tone: "neutral",
    });
  });

  test.each([
    { before: "1 millisecond", offsetMs: -1, label: "1 day left" },
    { before: "exactly 1 day", offsetMs: -ONE_DAY_MS, label: "1 day left" },
    { before: "1 day and 1 millisecond", offsetMs: -ONE_DAY_MS - 1, label: "2 days left" },
  ])("rounds the days left up $before before the end", ({ offsetMs, label }) => {
    expect(licenseStatusBadge(generateEvaluation(), at(offsetMs))?.label).toBe(label);
  });

  test("gives no badge once the viewer's clock passes the end of a valid license", () => {
    expect(licenseStatusBadge(generateEvaluation(), at(0))).toBeNull();
  });

  test("gives no badge for a valid license without an end date", () => {
    expect(licenseStatusBadge(generateLicensed(), at(0))).toBeNull();
  });

  test("gives a warning badge with the label of the situation when the license is not valid", () => {
    expect(licenseStatusBadge(generateEndedEvaluation(), at(4 * ONE_DAY_MS))).toEqual({
      label: "Evaluation ended",
      tone: "warning",
    });
  });

  test("gives a warning badge with a generic text when the API returns no label", () => {
    expect(licenseStatusBadge(generateEndedEvaluation({ label: null }), at(0))?.label).toBe(
      "Not valid"
    );
  });

  test.each(["not_required", "unknown"] as const)("gives no badge for the status %s", (status) => {
    const license = generateLicenseInfo({ status, ends_at: "2026-12-31T09:30:00Z" });

    expect(licenseStatusBadge(license, at(-ONE_DAY_MS))).toBeNull();
  });
});

describe("licenseStatusRows", () => {
  test("lists the dates, with the days left on the end date, while the end is ahead", () => {
    expect(rowsOf(generateEvaluation(), at(-27 * ONE_DAY_MS))).toEqual([
      { label: "Edition", value: "Enterprise" },
      { label: "Status", value: "Evaluation" },
      { label: "Start date", value: "2026-12-01" },
      { label: "End date", value: "2026-12-31 (27 days left)" },
      { label: "Deployment ID", value: "deployment-1", isCopyable: true },
    ]);
  });

  test("lists the dates, with the days since the end, once the end has passed", () => {
    expect(rowsOf(generateEndedEvaluation(), at(ONE_DAY_MS))).toEqual([
      { label: "Edition", value: "Enterprise" },
      { label: "Status", value: "Evaluation ended" },
      { label: "Start date", value: "2026-12-01" },
      { label: "End date", value: "2026-12-31 (ended 1 day ago)" },
      { label: "Deployment ID", value: "deployment-1", isCopyable: true },
    ]);
  });

  test.each([
    { after: "at the end itself", offsetMs: 0, timing: "ended today" },
    { after: "1 millisecond short of a day", offsetMs: ONE_DAY_MS - 1, timing: "ended today" },
    {
      after: "2 days and 23 hours",
      offsetMs: 3 * ONE_DAY_MS - 60 * 60 * 1000,
      timing: "ended 2 days ago",
    },
  ])("rounds the days since the end down $after", ({ offsetMs, timing }) => {
    expect(rowOf(generateEndedEvaluation(), "End date", at(offsetMs))).toBe(
      `2026-12-31 (${timing})`
    );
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
      expect(rowOf(generateLicenseInfo({ status, label: null }), "Status")).toBe(text);
    }
  );
});
