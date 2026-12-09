import { afterEach, describe, expect, test, vi } from "vitest";

import {
  DatePreferencesContext,
  type ResolvedDatePreferences,
} from "@/shared/context/date-preferences-context";

import { getAppInfo } from "@/entities/config/domain/use-cases/get-app-info";
import { ConfigContext } from "@/entities/config/ui/config-provider";
import type { LicenseInfo } from "@/entities/license/domain/model/license";

import { render } from "../../../../tests/components/render";
import {
  generateEndedEvaluation,
  generateEvaluation,
  generateLicensed,
  generateLicenseInfo,
} from "../../../../tests/fake/license";
import { LicenseStatus } from "./license-status";

vi.mock("@/entities/config/domain/use-cases/get-app-info");

const DEPLOYMENT_ID = "1f0a6c3e-2b4d-4e8f-9a1b-7c5d3e2f1a0b";
const UTC_PREFS: ResolvedDatePreferences = { pattern: "yyyy-MM-dd HH:mm", timezone: "UTC" };
const config = { installation_type: "enterprise" } as any;

function appInfo(license: LicenseInfo) {
  return {
    version: "1.13.0",
    deployment_id: DEPLOYMENT_ID,
    storage_encryption_enabled: false,
    license,
  };
}

async function renderStatus(license: LicenseInfo) {
  vi.mocked(getAppInfo).mockResolvedValue(appInfo(license));
  const component = await render(
    <ConfigContext value={config}>
      <DatePreferencesContext value={UTC_PREFS}>
        <LicenseStatus />
      </DatePreferencesContext>
    </ConfigContext>
  );
  await expect.element(component.getByText(DEPLOYMENT_ID)).toBeVisible();
  return component;
}

function evaluationMeter(status: Awaited<ReturnType<typeof renderStatus>>) {
  return status.getByRole("meter", { name: "License period" });
}

// Only Date is faked, and it keeps moving, so the queries and the component behave as with a real clock.
function setViewerClock(iso: string) {
  vi.useFakeTimers({ toFake: ["Date"], shouldAdvanceTime: true });
  vi.setSystemTime(new Date(iso));
}

afterEach(() => {
  vi.useRealTimers();
  vi.clearAllMocks();
});

describe("LicenseStatus", () => {
  test("shows the edition, the dates with the days left and no notice during an evaluation", async () => {
    // GIVEN
    setViewerClock("2026-12-04T09:30:00Z");

    // WHEN
    const status = await renderStatus(generateEvaluation());

    // THEN
    await expect
      .element(status.getByRole("heading", { name: "Infrahub Enterprise", exact: true }))
      .toBeVisible();
    await expect.element(status.getByText("Evaluation", { exact: true })).toBeVisible();
    await expect.element(evaluationMeter(status)).toHaveAttribute("aria-valuetext", "27 days left");
    await expect.element(status.getByText("Start date", { exact: true })).toBeVisible();
    await expect.element(status.getByText("2026-12-01", { exact: true })).toBeVisible();
    await expect.element(status.getByText("End date", { exact: true })).toBeVisible();
    await expect.element(status.getByText("2026-12-31", { exact: true })).toBeVisible();
    await expect
      .element(status.getByText(/you can run Infrahub Enterprise with all its features/))
      .toBeVisible();
    expect(status.getByRole("region", { name: "License notice" }).query()).toBeNull();
  });

  test("shows the days since the end and that production use needs a license once the evaluation has ended", async () => {
    // GIVEN
    setViewerClock("2027-01-04T09:30:00Z");

    // WHEN
    const status = await renderStatus(generateEndedEvaluation());

    // THEN
    await expect.element(status.getByText("Evaluation expired", { exact: true })).toBeVisible();
    await expect
      .element(evaluationMeter(status))
      .toHaveAttribute("aria-valuetext", "expired 4 days ago");
    await expect
      .element(status.getByText(/using it in a production environment requires a license/))
      .toBeVisible();
    expect(status.getByRole("region", { name: "License notice" }).query()).toBeNull();
  });

  test("shows the days left without a bar when the API returns no start date", async () => {
    // GIVEN
    setViewerClock("2026-12-04T09:30:00Z");

    // WHEN
    const status = await renderStatus(generateEvaluation({ starts_at: null }));

    // THEN
    await expect.element(status.getByText("27 days left", { exact: true })).toBeVisible();
    await expect.element(status.getByText("2026-12-31", { exact: true })).toBeVisible();
    expect(status.getByText("Start date", { exact: true }).query()).toBeNull();
    expect(evaluationMeter(status).query()).toBeNull();
  });

  test("shows no dates and no notice for a license without dates", async () => {
    // WHEN
    const status = await renderStatus(generateLicensed());

    // THEN
    await expect.element(status.getByText("Licensed", { exact: true })).toBeVisible();
    expect(evaluationMeter(status).query()).toBeNull();
    expect(status.getByText(/evaluation/i).query()).toBeNull();
    expect(status.getByRole("region", { name: "License notice" }).query()).toBeNull();
  });

  test.each([
    { status: "unknown", text: "Could not be determined" },
    { status: "invalid", text: "Not valid" },
  ])("shows $text for the status $status without a label", async ({ status, text }) => {
    // WHEN
    const page = await renderStatus(
      generateLicenseInfo({ status: status as LicenseInfo["status"], label: null })
    );

    // THEN
    await expect.element(page.getByText(text, { exact: true })).toBeVisible();
  });

  test("links to the license agreement and offers to copy the deployment ID only", async () => {
    // WHEN
    const status = await renderStatus(generateLicenseInfo({ status: "unknown" }));

    // THEN
    await expect
      .element(status.getByRole("link", { name: "License agreement" }))
      .toHaveAttribute("href", "https://example.com/infrahub-license-agreement");
    await expect.element(status.getByRole("button", { name: "Copy Deployment ID" })).toBeVisible();
    expect(status.getByRole("button", { name: /^Copy / }).elements()).toHaveLength(1);
  });

  test("shows what Infrahub Enterprise adds, with a link to the comparison of the editions", async () => {
    // WHEN
    const status = await renderStatus(generateLicensed());

    // THEN
    await expect
      .element(status.getByRole("heading", { name: "What Infrahub Enterprise adds" }))
      .toBeVisible();
    await expect
      .element(status.getByRole("link", { name: "Compare the editions" }))
      .toHaveAttribute("href", "https://docs.infrahub.app/overview/community-vs-enterprise");
  });

  test("offers to contact OpsMill", async () => {
    // WHEN
    const status = await renderStatus(generateLicensed());

    // THEN
    await expect
      .element(status.getByRole("link", { name: "license@opsmill.com" }))
      .toHaveAttribute("href", "mailto:license@opsmill.com");
  });
});
