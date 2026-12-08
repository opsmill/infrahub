import { afterEach, describe, expect, test, vi } from "vitest";

import { AuthContext, type AuthContextType } from "@/entities/authentication/ui/auth-provider";
import { getAppInfo } from "@/entities/config/domain/use-cases/get-app-info";
import type { LicenseInfo } from "@/entities/license/domain/model/license";

import { render } from "../../../../tests/components/render";
import { generateEndedEvaluation, generateEvaluation } from "../../../../tests/fake/license";
import { LICENSE_BANNER_HEIGHT_VARIABLE, LicenseBanner } from "./license-banner";

vi.mock("@/entities/config/domain/use-cases/get-app-info");

const SIGNED_IN: AuthContextType = {
  accessToken: "token",
  isAuthenticated: true,
  setToken: () => {},
  user: { id: "user-1" },
};

function mockLicense(license: LicenseInfo) {
  vi.mocked(getAppInfo).mockResolvedValue({
    version: "1.13.0",
    deployment_id: "1f0a6c3e-2b4d-4e8f-9a1b-7c5d3e2f1a0b",
    storage_encryption_enabled: false,
    license,
  });
}

function bannerHeightVariable() {
  return document.documentElement.style.getPropertyValue(LICENSE_BANNER_HEIGHT_VARIABLE);
}

afterEach(() => {
  document.documentElement.style.removeProperty(LICENSE_BANNER_HEIGHT_VARIABLE);
  vi.clearAllMocks();
});

describe("LicenseBanner height", () => {
  test("publishes its height so pages sized from the viewport leave room for it", async () => {
    // GIVEN
    mockLicense(generateEndedEvaluation());

    // WHEN
    const component = await render(
      <AuthContext value={SIGNED_IN}>
        <LicenseBanner />
      </AuthContext>
    );

    // THEN
    const banner = component.getByRole("region", { name: "License notice" });
    await expect.element(banner).toBeVisible();
    await vi.waitFor(() =>
      expect(bannerHeightVariable()).toBe(`${(banner.element() as HTMLElement).offsetHeight}px`)
    );
  });

  test("removes its height once it is gone", async () => {
    // GIVEN
    mockLicense(generateEndedEvaluation());
    const component = await render(
      <AuthContext value={SIGNED_IN}>
        <LicenseBanner />
      </AuthContext>
    );
    await vi.waitFor(() => expect(bannerHeightVariable()).not.toBe(""));

    // WHEN
    await component.unmount();

    // THEN
    expect(bannerHeightVariable()).toBe("");
  });

  test("publishes no height when the API asks for no banner", async () => {
    // GIVEN
    mockLicense(generateEvaluation());

    // WHEN
    await render(
      <AuthContext value={SIGNED_IN}>
        <LicenseBanner />
      </AuthContext>
    );

    // THEN
    await vi.waitFor(() => expect(getAppInfo).toHaveBeenCalled());
    expect(bannerHeightVariable()).toBe("");
  });
});
