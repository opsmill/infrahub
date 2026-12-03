import { focusManager } from "@tanstack/react-query";
import { afterEach, describe, expect, test, vi } from "vitest";

import {
  DatePreferencesContext,
  type ResolvedDatePreferences,
} from "@/shared/context/date-preferences-context";

import { AuthContext, type AuthContextType } from "@/entities/authentication/ui/auth-provider";
import { getAppInfo } from "@/entities/config/domain/use-cases/get-app-info";
import { useGetAppInfo } from "@/entities/config/ui/queries/get-app-info.query";
import type { LicenseInfo } from "@/entities/license/domain/model/license";

import { render } from "../../../../tests/components/render";
import { generateEndedEvaluation, generateLicenseInfo } from "../../../../tests/fake/license";
import { LicenseBanner } from "./license-banner";

vi.mock("@/entities/config/domain/use-cases/get-app-info");

const ENDED_TEXT =
  "Your Infrahub Enterprise evaluation ended on 2026-12-31. Continued use requires a license from OpsMill. Contact OpsMill at contact@opsmill.com.";

const SIGNED_IN: AuthContextType = {
  accessToken: "token",
  isAuthenticated: true,
  setToken: () => {},
  user: { id: "user-1" },
};

const ANONYMOUS: AuthContextType = {
  accessToken: "",
  isAuthenticated: false,
  setToken: () => {},
  user: null,
};

const UTC_PREFS: ResolvedDatePreferences = { pattern: "yyyy-MM-dd HH:mm", timezone: "UTC" };

function appInfo(license: LicenseInfo) {
  return {
    version: "1.13.0",
    deployment_id: "1f0a6c3e-2b4d-4e8f-9a1b-7c5d3e2f1a0b",
    storage_encryption_enabled: false,
    license,
  };
}

function AppInfoLoaded() {
  const { data } = useGetAppInfo();
  return data ? <span>app info loaded</span> : null;
}

function renderBanner(
  auth: AuthContextType = SIGNED_IN,
  preferences: ResolvedDatePreferences = UTC_PREFS
) {
  return render(
    <AuthContext value={auth}>
      <DatePreferencesContext value={preferences}>
        <LicenseBanner />
        <AppInfoLoaded />
      </DatePreferencesContext>
    </AuthContext>
  );
}

afterEach(() => {
  focusManager.setFocused(undefined);
  vi.clearAllMocks();
});

describe("LicenseBanner", () => {
  test("tells a signed-in user that the evaluation ended and how to contact OpsMill", async () => {
    // GIVEN
    vi.mocked(getAppInfo).mockResolvedValue(appInfo(generateEndedEvaluation()));

    // WHEN
    const component = await renderBanner();

    // THEN
    const banner = component.getByRole("region", { name: "License notice" });
    await expect.element(banner).toHaveTextContent(ENDED_TEXT);
    await expect
      .element(banner.getByRole("link", { name: "contact@opsmill.com" }))
      .toHaveAttribute("href", "mailto:contact@opsmill.com");
  });

  test("shows the banner to a visitor who is not signed in", async () => {
    // GIVEN
    vi.mocked(getAppInfo).mockResolvedValue(appInfo(generateEndedEvaluation()));

    // WHEN
    const component = await renderBanner(ANONYMOUS);

    // THEN
    await expect
      .element(component.getByRole("region", { name: "License notice" }))
      .toHaveTextContent(ENDED_TEXT);
  });

  test("offers no way to close the banner", async () => {
    // GIVEN
    vi.mocked(getAppInfo).mockResolvedValue(appInfo(generateEndedEvaluation()));

    // WHEN
    const component = await renderBanner();

    // THEN
    await expect.element(component.getByRole("region", { name: "License notice" })).toBeVisible();
    expect(component.getByRole("button").query()).toBeNull();
  });

  test("shows the end date in the user's preferred time zone", async () => {
    // GIVEN
    vi.mocked(getAppInfo).mockResolvedValue(
      appInfo(generateEndedEvaluation({ ends_at: "2026-12-31T20:00:00Z" }))
    );

    // WHEN
    const component = await renderBanner(SIGNED_IN, {
      pattern: "yyyy-MM-dd HH:mm",
      timezone: "Pacific/Auckland",
    });

    // THEN
    await expect
      .element(component.getByRole("region", { name: "License notice" }))
      .toHaveTextContent(ENDED_TEXT.replace("2026-12-31", "2027-01-01"));
  });

  test("shows nothing while the evaluation runs", async () => {
    // GIVEN
    vi.mocked(getAppInfo).mockResolvedValue(
      appInfo(
        generateLicenseInfo({
          state: "evaluation",
          accepted: "eval",
          starts_at: "2026-12-01T09:30:00Z",
          ends_at: "2026-12-31T09:30:00Z",
          days_remaining: 12,
        })
      )
    );

    // WHEN
    const component = await renderBanner();

    // THEN
    await expect.element(component.getByText("app info loaded")).toBeVisible();
    expect(component.getByRole("region", { name: "License notice" }).query()).toBeNull();
  });

  test("shows the banner after a refresh, without a reload, once the evaluation has ended", async () => {
    // GIVEN
    vi.mocked(getAppInfo)
      .mockResolvedValueOnce(appInfo(generateLicenseInfo({ state: "evaluation" })))
      .mockResolvedValue(appInfo(generateEndedEvaluation()));
    const component = await renderBanner();
    await vi.waitFor(() => expect(getAppInfo).toHaveBeenCalledTimes(1));
    focusManager.setFocused(false);

    // WHEN
    focusManager.setFocused(true);

    // THEN
    await expect
      .element(component.getByRole("region", { name: "License notice" }))
      .toHaveTextContent(ENDED_TEXT);
  });
});
