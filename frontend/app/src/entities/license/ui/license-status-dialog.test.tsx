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
import { LicenseStatusDialog } from "./license-status-dialog";

vi.mock("@/entities/config/domain/use-cases/get-app-info");

const DEPLOYMENT_ID = "1f0a6c3e-2b4d-4e8f-9a1b-7c5d3e2f1a0b";
const ENDED_TEXT =
  "Your Infrahub Enterprise evaluation ended on 2026-12-31. Continued use requires a license from OpsMill. Contact OpsMill at contact@opsmill.com.";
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

async function renderDialog(license: LicenseInfo, onOpenChange = vi.fn()) {
  vi.mocked(getAppInfo).mockResolvedValue(appInfo(license));
  const component = await render(
    <ConfigContext value={config}>
      <DatePreferencesContext value={UTC_PREFS}>
        <LicenseStatusDialog isOpen onOpenChange={onOpenChange} />
      </DatePreferencesContext>
    </ConfigContext>
  );
  const dialog = component.getByRole("dialog", { name: "License" });
  await expect.element(dialog.getByText(DEPLOYMENT_ID)).toBeVisible();
  return dialog;
}

async function expectRow(
  dialog: Awaited<ReturnType<typeof renderDialog>>,
  label: string,
  value: string
) {
  await expect.element(dialog.getByText(label, { exact: true })).toBeVisible();
  await expect.element(dialog.getByText(value, { exact: true })).toBeVisible();
}

// Only Date is faked, and it keeps moving, so the queries and the dialog behave as with a real clock.
function setViewerClock(iso: string) {
  vi.useFakeTimers({ toFake: ["Date"], shouldAdvanceTime: true });
  vi.setSystemTime(new Date(iso));
}

afterEach(() => {
  vi.useRealTimers();
  vi.clearAllMocks();
});

describe("LicenseStatusDialog", () => {
  test("shows the evaluation dates, with the days left on the end, and no notice during an evaluation", async () => {
    // GIVEN
    setViewerClock("2026-12-04T09:30:00Z");
    const license = generateEvaluation();

    // WHEN
    const dialog = await renderDialog(license);

    // THEN
    await expectRow(dialog, "Edition", "Enterprise");
    await expectRow(dialog, "State", "Evaluation");
    await expectRow(dialog, "Evaluation start", "2026-12-01");
    await expectRow(dialog, "Evaluation end", "2026-12-31 (27 days left)");
    expect(dialog.getByRole("region", { name: "License notice" }).query()).toBeNull();
  });

  test("shows the banner's notice and the days since the end once the evaluation has ended", async () => {
    // GIVEN
    setViewerClock("2027-01-04T09:30:00Z");
    const license = generateEndedEvaluation();

    // WHEN
    const dialog = await renderDialog(license);

    // THEN
    const notice = dialog.getByRole("region", { name: "License notice" });
    await expect.element(notice).toHaveTextContent(ENDED_TEXT);
    await expect
      .element(notice.getByRole("link", { name: "contact@opsmill.com" }))
      .toHaveAttribute("href", "mailto:contact@opsmill.com");
    await expectRow(dialog, "State", "Evaluation ended");
    await expectRow(dialog, "Evaluation end", "2026-12-31 (ended 4 days ago)");
  });

  test("shows no date row and no notice for a licensed deployment", async () => {
    // GIVEN
    const license = generateLicensed();

    // WHEN
    const dialog = await renderDialog(license);

    // THEN
    await expectRow(dialog, "State", "Licensed");
    for (const label of ["Evaluation start", "Evaluation end"]) {
      expect(dialog.getByText(label, { exact: true }).query()).toBeNull();
    }
    expect(dialog.getByRole("region", { name: "License notice" }).query()).toBeNull();
  });

  test.each([{ state: "unknown" }, { state: "license_missing" }])(
    "says the state could not be determined for the state $state",
    async ({ state }) => {
      // GIVEN
      const license = generateLicenseInfo({ state: state as LicenseInfo["state"] });

      // WHEN
      const dialog = await renderDialog(license);

      // THEN
      await expectRow(dialog, "State", "Could not be determined");
      await expectRow(dialog, "Deployment ID", DEPLOYMENT_ID);
    }
  );

  test("offers to copy the deployment ID only", async () => {
    // GIVEN
    const license = generateEvaluation();

    // WHEN
    const dialog = await renderDialog(license);

    // THEN
    await expect.element(dialog.getByRole("button", { name: "Copy Deployment ID" })).toBeVisible();
    expect(dialog.getByRole("button", { name: /^Copy / }).elements()).toHaveLength(1);
  });

  test("closes with the close button", async () => {
    // GIVEN
    const onOpenChange = vi.fn();
    const dialog = await renderDialog(generateEvaluation(), onOpenChange);

    // WHEN
    await dialog.getByRole("button", { name: "Close" }).click();

    // THEN
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });
});
