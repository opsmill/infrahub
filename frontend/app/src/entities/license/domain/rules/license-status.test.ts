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

function rowsOf(license: LicenseInfo) {
  return licenseStatusRows(
    { license, edition: "Enterprise", deploymentId: "deployment-1" },
    formatDay
  );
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
  test("gives the days left during an evaluation", () => {
    expect(licenseStatusBadge(generateEvaluation({ days_remaining: 27 }))).toEqual({
      label: "27 days left",
      tone: "neutral",
    });
  });

  test("says one day, not one days", () => {
    expect(licenseStatusBadge(generateEvaluation({ days_remaining: 1 }))?.label).toBe("1 day left");
  });

  test("gives no badge during an evaluation without a day count", () => {
    expect(licenseStatusBadge(generateEvaluation({ days_remaining: null }))).toBeNull();
  });

  test("gives a warning badge once the evaluation has ended", () => {
    expect(licenseStatusBadge(generateEndedEvaluation())).toEqual({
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
    expect(licenseStatusBadge(generateLicenseInfo({ state }))).toBeNull();
  });
});

describe("licenseStatusRows", () => {
  test("lists the evaluation dates, with the days left on the end, during an evaluation", () => {
    expect(rowsOf(generateEvaluation())).toEqual([
      { label: "Edition", value: "Enterprise" },
      { label: "State", value: "Evaluation" },
      { label: "Evaluation start", value: "2026-12-01" },
      { label: "Evaluation end", value: "2026-12-31 (27 days left)" },
      { label: "Deployment ID", value: "deployment-1", isCopyable: true },
    ]);
  });

  test("lists the evaluation dates, with the days since the end, once it has ended", () => {
    expect(rowsOf(generateEndedEvaluation({ days_since_end: 1 }))).toEqual([
      { label: "Edition", value: "Enterprise" },
      { label: "State", value: "Evaluation ended" },
      { label: "Evaluation start", value: "2026-12-01" },
      { label: "Evaluation end", value: "2026-12-31 (ended 1 day ago)" },
      { label: "Deployment ID", value: "deployment-1", isCopyable: true },
    ]);
  });

  test("says an evaluation that ended less than a day ago ended today", () => {
    const endRow = rowsOf(generateEndedEvaluation({ days_since_end: 0 })).find(
      (row) => row.label === "Evaluation end"
    );

    expect(endRow?.value).toBe("2026-12-31 (ended today)");
  });

  test("shows the end date alone when the API returns no day count", () => {
    const endRow = rowsOf(generateEvaluation({ days_remaining: null })).find(
      (row) => row.label === "Evaluation end"
    );

    expect(endRow?.value).toBe("2026-12-31");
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
