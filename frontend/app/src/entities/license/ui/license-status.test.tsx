import { focusManager } from "@tanstack/react-query";
import { afterEach, describe, expect, test, vi } from "vitest";

import {
  DatePreferencesContext,
  type ResolvedDatePreferences,
} from "@/shared/context/date-preferences-context";

import { getAppInfo } from "@/entities/config/domain/use-cases/get-app-info";
import { ConfigContext } from "@/entities/config/ui/config-provider";
import type { LicenseInfo } from "@/entities/license/domain/model/license";

import { render } from "../../../../tests/components/render";
import { generateConfig } from "../../../../tests/fake/config";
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
const config = generateConfig({ installation_type: "enterprise" });

function appInfo(license: LicenseInfo) {
  return {
    version: "1.13.0",
    deployment_id: DEPLOYMENT_ID,
    storage_encryption_enabled: false,
    license,
  };
}

async function renderStatus(license: LicenseInfo, preferences = UTC_PREFS) {
  vi.mocked(getAppInfo).mockResolvedValue(appInfo(license));
  const component = await render(
    <ConfigContext value={config}>
      <DatePreferencesContext value={preferences}>
        <LicenseStatus />
      </DatePreferencesContext>
    </ConfigContext>
  );
  await expect.element(component.getByText(DEPLOYMENT_ID)).toBeVisible();
  return component;
}

// Only Date is faked, and it keeps moving, so the queries and the component behave as with a real clock.
function setViewerClock(iso: string) {
  vi.useFakeTimers({ toFake: ["Date"], shouldAdvanceTime: true });
  vi.setSystemTime(new Date(iso));
}

afterEach(() => {
  focusManager.setFocused(undefined);
  vi.useRealTimers();
  vi.clearAllMocks();
});

describe("LicenseStatus", () => {
  test("keeps contact details available while loading and recovers after retry", async () => {
    let fail!: (error: Error) => void;
    const pending = new Promise<ReturnType<typeof appInfo>>((_, reject) => {
      fail = reject;
    });
    vi.mocked(getAppInfo)
      .mockReturnValueOnce(pending)
      .mockResolvedValue(appInfo(generateEvaluation()));
    const page = await render(
      <ConfigContext value={config}>
        <LicenseStatus />
      </ConfigContext>
    );
    await expect.element(page.getByText("Loading license details…")).toBeVisible();
    await expect.element(page.getByRole("link", { name: "Contact us" })).toBeVisible();

    fail(new Error("Service unavailable"));
    await expect
      .element(page.getByRole("alert").getByText("Could not load license details."))
      .toBeVisible();
    await expect.element(page.getByRole("link", { name: "Contact us" })).toBeVisible();
    await page.getByRole("button", { name: "Retry" }).click();

    await expect.element(page.getByText(DEPLOYMENT_ID)).toBeVisible();
    expect(page.getByRole("alert").query()).toBeNull();
  });

  test("keeps the last license on refresh failure and updates it on retry", async () => {
    const page = await renderStatus(generateEvaluation());
    vi.mocked(getAppInfo)
      .mockRejectedValueOnce(new Error("Service unavailable"))
      .mockResolvedValue(appInfo(generateLicensed()));

    focusManager.setFocused(false);
    focusManager.setFocused(true);

    const alert = page.getByRole("alert");
    await expect.element(alert.getByText("Could not refresh license details.")).toBeVisible();
    await expect.element(page.getByText("Evaluation", { exact: true })).toBeVisible();
    await expect.element(page.getByText(DEPLOYMENT_ID)).toBeVisible();
    await alert.getByRole("button", { name: "Retry" }).click();

    await expect.element(page.getByText("Licensed", { exact: true })).toBeVisible();
    expect(alert.query()).toBeNull();
  });

  test("explains when a successful response has no usable license", async () => {
    vi.mocked(getAppInfo).mockResolvedValue({
      ...appInfo(generateLicensed()),
      license: null,
    } as unknown as ReturnType<typeof appInfo>);
    const page = await render(
      <ConfigContext value={config}>
        <LicenseStatus />
      </ConfigContext>
    );
    await expect
      .element(page.getByRole("alert").getByText("License details are unavailable."))
      .toBeVisible();
    await expect.element(page.getByRole("link", { name: "Contact us" })).toBeVisible();
  });

  test("shows the end date without a countdown for an invalid future evaluation", async () => {
    setViewerClock("2026-11-28T12:00:00Z");
    const page = await renderStatus(generateEvaluation({ status: "invalid" }));
    await expect.element(page.getByText("Evaluation expired", { exact: true })).toBeVisible();
    await expect.element(page.getByText("2026-12-31", { exact: true })).toBeVisible();
  });

  test("shows the edition, the dates with the days left and no note or notice during an evaluation", async () => {
    // GIVEN
    setViewerClock("2026-12-04T09:30:00Z");

    // WHEN
    const status = await renderStatus(generateEvaluation());

    // THEN
    await expect
      .element(status.getByRole("heading", { name: "Infrahub Enterprise", exact: true }))
      .toBeVisible();
    await expect.element(status.getByText("Evaluation", { exact: true })).toBeVisible();
    await expect.element(status.getByText("Start date", { exact: true })).toBeVisible();
    await expect.element(status.getByText("2026-12-01", { exact: true })).toBeVisible();
    await expect.element(status.getByText("End date", { exact: true })).toBeVisible();
    await expect
      .element(status.getByText("2026-12-31 (27 days left)", { exact: true }))
      .toBeVisible();
    expect(status.getByText(/evaluation period/).query()).toBeNull();
    expect(status.getByRole("region", { name: "License notice" }).query()).toBeNull();
  });

  test.each([
    {
      license: generateEvaluation(),
      before: "2026-12-04T22:59:00Z",
      initial: "27 days left",
      next: "26 days left",
    },
    {
      license: generateEndedEvaluation(),
      before: "2027-01-04T22:59:00Z",
      initial: "expired 4 days ago",
      next: "expired 5 days ago",
    },
  ])(
    "updates $initial at midnight in the viewer's time zone without a refetch",
    async ({ license, before, initial, next }) => {
      // GIVEN
      vi.useFakeTimers({ toFake: ["Date", "setTimeout", "clearTimeout"], shouldAdvanceTime: true });
      vi.setSystemTime(new Date(before));
      const status = await renderStatus(license, { ...UTC_PREFS, timezone: "Europe/Paris" });
      await expect.element(status.getByText(`2026-12-31 (${initial})`)).toBeVisible();

      // WHEN
      await vi.advanceTimersByTimeAsync(2 * 60 * 1000);

      // THEN
      await expect.element(status.getByText(`2026-12-31 (${next})`)).toBeVisible();
      expect(getAppInfo).toHaveBeenCalledTimes(1);
    }
  );

  test("shows the days since the end and points to OpsMill once the evaluation has ended", async () => {
    // GIVEN
    setViewerClock("2027-01-04T09:30:00Z");

    // WHEN
    const status = await renderStatus(generateEndedEvaluation());

    // THEN
    await expect.element(status.getByText("Evaluation expired", { exact: true })).toBeVisible();
    await expect
      .element(status.getByText("2026-12-31 (expired 4 days ago)", { exact: true }))
      .toBeVisible();
    await expect
      .element(status.getByText(/To continue using Infrahub Enterprise, contact OpsMill\./))
      .toBeVisible();
    expect(status.getByRole("region", { name: "License notice" }).query()).toBeNull();
  });

  test("shows the end date alone when the API returns no start date", async () => {
    // GIVEN
    setViewerClock("2026-12-04T09:30:00Z");

    // WHEN
    const status = await renderStatus(generateEvaluation({ starts_at: null }));

    // THEN
    await expect
      .element(status.getByText("2026-12-31 (27 days left)", { exact: true }))
      .toBeVisible();
    expect(status.getByText("Start date", { exact: true }).query()).toBeNull();
  });

  test("shows no dates and no notice for a license without dates", async () => {
    // WHEN
    const status = await renderStatus(generateLicensed());

    // THEN
    await expect.element(status.getByText("Licensed", { exact: true })).toBeVisible();
    expect(status.getByText("Start date", { exact: true }).query()).toBeNull();
    expect(status.getByText("End date", { exact: true }).query()).toBeNull();
    expect(status.getByText(/evaluation/i).query()).toBeNull();
    expect(status.getByRole("region", { name: "License notice" }).query()).toBeNull();
  });

  test.each([
    { status: "unknown", text: "Status unavailable" },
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
    const status = await renderStatus(generateEvaluation());
    await expect.element(status.getByText("Start date")).toBeVisible();
    await expect.element(status.getByText("End date")).toBeVisible();

    // THEN
    await expect
      .element(status.getByRole("link", { name: "License agreement" }))
      .toHaveAttribute("href", "https://opsmill.com/legal");
    await expect.element(status.getByRole("button", { name: "Copy Deployment ID" })).toBeVisible();
    expect(status.getByRole("button", { name: /^Copy / }).elements()).toHaveLength(1);
  });

  test("shows what Infrahub Enterprise adds, with a link to the comparison of the editions", async () => {
    // WHEN
    const status = await renderStatus(generateLicensed());

    // THEN
    await expect
      .element(status.getByRole("heading", { name: "Included in Infrahub Enterprise" }))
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
      .element(status.getByRole("link", { name: "Contact us" }))
      .toHaveAttribute("href", "https://opsmill.com/pricing/");
  });
});
