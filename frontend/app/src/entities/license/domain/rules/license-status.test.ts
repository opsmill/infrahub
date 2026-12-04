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
const UNKNOWN_TO_THIS_BUILD = "license_missing" as LicenseInfo["state"];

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

function endRowOf(license: LicenseInfo, now: Date) {
  return rowsOf(license, now).find((row) => row.label === "Evaluation end")?.value;
}

describe("showsLicenseStatus", () => {
  test("hides the license status when the deployment needs no license", () => {
    expect(showsLicenseStatus(generateLicenseInfo({ state: "not_required" }))).toBe(false);
  });

  test.each([
    { state: "evaluation" },
    { state: "evaluation_ended" },
    { state: "licensed" },
    { state: "unknown" },
    { state: UNKNOWN_TO_THIS_BUILD },
  ] as const)("shows the license status for the state $state", ({ state }) => {
    expect(showsLicenseStatus(generateLicenseInfo({ state }))).toBe(true);
  });
});

describe("licenseStatusBadge", () => {
  test("gives the days left during an evaluation, counted from the viewer's clock", () => {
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

  test("gives no day count once the viewer's clock passes the end of a running evaluation", () => {
    expect(licenseStatusBadge(generateEvaluation(), at(0))).toBeNull();
  });

  test("gives no badge during an evaluation without an end date", () => {
    expect(licenseStatusBadge(generateEvaluation({ ends_at: null }), at(0))).toBeNull();
  });

  test("gives a warning badge once the evaluation has ended", () => {
    expect(licenseStatusBadge(generateEndedEvaluation(), at(4 * ONE_DAY_MS))).toEqual({
      label: "Ended",
      tone: "warning",
    });
  });

  test.each([
    { state: "not_required" },
    { state: "licensed" },
    { state: "unknown" },
    { state: UNKNOWN_TO_THIS_BUILD },
  ] as const)("gives no badge for the state $state", ({ state }) => {
    expect(licenseStatusBadge(generateLicenseInfo({ state }), at(0))).toBeNull();
  });
});

describe("licenseStatusRows", () => {
  test("lists the evaluation dates, with the days left on the end, during an evaluation", () => {
    expect(rowsOf(generateEvaluation(), at(-27 * ONE_DAY_MS))).toEqual([
      { label: "Edition", value: "Enterprise" },
      { label: "State", value: "Evaluation" },
      { label: "Evaluation start", value: "2026-12-01" },
      { label: "Evaluation end", value: "2026-12-31 (27 days left)" },
      { label: "Deployment ID", value: "deployment-1", isCopyable: true },
    ]);
  });

  test("lists the evaluation dates, with the days since the end, once it has ended", () => {
    expect(rowsOf(generateEndedEvaluation(), at(ONE_DAY_MS))).toEqual([
      { label: "Edition", value: "Enterprise" },
      { label: "State", value: "Evaluation ended" },
      { label: "Evaluation start", value: "2026-12-01" },
      { label: "Evaluation end", value: "2026-12-31 (ended 1 day ago)" },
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
    expect(endRowOf(generateEndedEvaluation(), at(offsetMs))).toBe(`2026-12-31 (${timing})`);
  });

  test("says ended today when the viewer's clock is still before the end of an ended evaluation", () => {
    expect(endRowOf(generateEndedEvaluation(), at(-ONE_DAY_MS))).toBe("2026-12-31 (ended today)");
  });

  test("shows the end date alone once the viewer's clock passes the end of a running evaluation", () => {
    expect(endRowOf(generateEvaluation(), at(ONE_DAY_MS))).toBe("2026-12-31");
  });

  test("lists no date row when the API returns none", () => {
    expect(rowsOf(generateLicensed())).toEqual([
      { label: "Edition", value: "Enterprise" },
      { label: "State", value: "Licensed" },
      { label: "Deployment ID", value: "deployment-1", isCopyable: true },
    ]);
  });

  test.each([{ state: "unknown" }, { state: UNKNOWN_TO_THIS_BUILD }] as const)(
    "says the state could not be determined for the state $state",
    ({ state }) => {
      const stateRow = rowsOf(generateLicenseInfo({ state })).find((row) => row.label === "State");

      expect(stateRow?.value).toBe("Could not be determined");
    }
  );
});
