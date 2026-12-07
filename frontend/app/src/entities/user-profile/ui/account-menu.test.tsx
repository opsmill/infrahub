import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { AuthContext, type AuthContextType } from "@/entities/authentication/ui/auth-provider";
import { getAppInfo } from "@/entities/config/domain/use-cases/get-app-info";
import { ConfigContext } from "@/entities/config/ui/config-provider";
import { ThemeProvider } from "@/entities/config/ui/theme-provider";
import type { LicenseInfo } from "@/entities/license/domain/model/license";
import { MANAGE_GLOBAL_PREFERENCES } from "@/entities/permission/domain/model/permission";
import { hasGlobalPermission } from "@/entities/permission/domain/use-cases/has-global-permission";
import { getAccountProfile } from "@/entities/user-profile/domain/use-cases/get-account-profile";

import { render } from "../../../../tests/components/render";
import {
  generateEndedEvaluation,
  generateEvaluation,
  generateLicensed,
  generateLicenseInfo,
} from "../../../../tests/fake/license";
import { AccountMenu } from "./account-menu";

vi.mock("@/entities/permission/domain/use-cases/has-global-permission");
vi.mock("@/entities/user-profile/domain/use-cases/get-account-profile");
vi.mock("@/entities/config/domain/use-cases/get-app-info");

const auth: AuthContextType = {
  isAuthenticated: true,
  accessToken: "t",
  setToken: () => {},
  user: { id: "u" },
};

const config = { installation_type: "community" } as any;

describe("AccountMenu", () => {
  beforeEach(() => {
    // The theme persists to storage and to the document element, both of which outlive a render.
    localStorage.clear();
    document.documentElement.classList.remove("dark");
    vi.mocked(getAccountProfile).mockResolvedValue({
      name: { value: "admin" },
      label: { value: "Admin" },
    } as any);
    vi.mocked(getAppInfo).mockResolvedValue({
      version: "1.8.4",
      deployment_id: "abc-123-def",
      storage_encryption_enabled: false,
      license: {
        status: "not_required",
        kind: null,
        label: null,
        starts_at: null,
        ends_at: null,
        banner: { audience: "none", message: null, link: null },
      },
    });
  });

  test("shows the Global preferences menu item when the user can manage them", async () => {
    vi.mocked(hasGlobalPermission).mockResolvedValue(true);

    const component = await render(
      <ConfigContext value={config}>
        <ThemeProvider>
          <AuthContext value={auth}>
            <AccountMenu />
          </AuthContext>
        </ThemeProvider>
      </ConfigContext>
    );
    await component.getByTestId("authenticated-menu-trigger").click();

    const menuItem = component.getByRole("menuitem", { name: "Global preferences" });
    await expect.element(menuItem).toBeVisible();
    await expect
      .element(menuItem)
      .toHaveAttribute("href", expect.stringContaining("/global-preferences"));
  });

  test("hides the Global preferences menu item when the user cannot manage them", async () => {
    vi.mocked(hasGlobalPermission).mockResolvedValue(false);

    const component = await render(
      <ConfigContext value={config}>
        <ThemeProvider>
          <AuthContext value={auth}>
            <AccountMenu />
          </AuthContext>
        </ThemeProvider>
      </ConfigContext>
    );
    await component.getByTestId("authenticated-menu-trigger").click();

    await vi.waitFor(() => {
      expect(hasGlobalPermission).toHaveBeenCalledWith(MANAGE_GLOBAL_PREFERENCES);
    });
    await expect
      .element(component.getByRole("menuitem", { name: "Account settings" }))
      .toBeVisible();
    expect(component.getByRole("menuitem", { name: "Global preferences" }).elements()).toHaveLength(
      0
    );
  });

  test("names the choice on the Theme item and checks it in the submenu, tagging only dark", async () => {
    // GIVEN
    vi.mocked(hasGlobalPermission).mockResolvedValue(false);
    localStorage.setItem("infrahub.theme.choice", "dark");
    const component = await render(
      <ConfigContext value={config}>
        <ThemeProvider>
          <AuthContext value={auth}>
            <AccountMenu />
          </AuthContext>
        </ThemeProvider>
      </ConfigContext>
    );

    // WHEN
    await component.getByTestId("authenticated-menu-trigger").click();
    const themeItem = component.getByRole("menuitem", { name: "Theme", exact: true });
    await themeItem.click();

    // THEN
    await expect.element(themeItem).toMatchTextContent("Dark");
    const dark = component.getByRole("menuitemradio", { name: "Dark", exact: true });
    await expect.element(dark).toHaveAttribute("aria-checked", "true");
    await expect.element(dark).toMatchTextContent("alpha");
    for (const name of ["Light", "System"]) {
      const option = component.getByRole("menuitemradio", { name, exact: true });
      await expect.element(option).toHaveAttribute("aria-checked", "false");
      await expect.element(option).not.toMatchTextContent("alpha");
    }
  });

  test("choosing System follows the desktop and stores the choice", async () => {
    // GIVEN
    vi.mocked(hasGlobalPermission).mockResolvedValue(false);
    expect(window.matchMedia("(prefers-color-scheme: dark)").matches).toBe(false);
    localStorage.setItem("infrahub.theme.choice", "dark");
    const component = await render(
      <ConfigContext value={config}>
        <ThemeProvider>
          <AuthContext value={auth}>
            <AccountMenu />
          </AuthContext>
        </ThemeProvider>
      </ConfigContext>
    );
    expect(document.documentElement.classList.contains("dark")).toBe(true);

    // WHEN
    await component.getByTestId("authenticated-menu-trigger").click();
    await component.getByRole("menuitem", { name: "Theme", exact: true }).click();
    await component.getByRole("menuitemradio", { name: "System", exact: true }).click();

    // THEN
    await expect.poll(() => document.documentElement.classList.contains("dark")).toBe(false);
    expect(localStorage.getItem("infrahub.theme.choice")).toBe("system");
  });
});

describe("AccountMenu license status", () => {
  const anonymous: AuthContextType = {
    isAuthenticated: false,
    accessToken: "",
    setToken: () => {},
    user: null,
  };

  function appInfo(license: LicenseInfo) {
    return {
      version: "1.13.0",
      deployment_id: "abc-123-def",
      storage_encryption_enabled: false,
      license,
    };
  }

  async function openMenu(license: LicenseInfo, authContext: AuthContextType = auth) {
    vi.mocked(getAppInfo).mockResolvedValue(appInfo(license));
    const component = await render(
      <ConfigContext value={{ installation_type: "enterprise" } as any}>
        <ThemeProvider>
          <AuthContext value={authContext}>
            <AccountMenu />
          </AuthContext>
        </ThemeProvider>
      </ConfigContext>
    );
    const trigger = authContext.isAuthenticated
      ? component.getByTestId("authenticated-menu-trigger")
      : component.getByTestId("unauthenticated-menu-trigger");
    await trigger.click();
    await expect.element(component.getByRole("menuitem", { name: "About Infrahub" })).toBeVisible();
    return component;
  }

  async function entryText(component: Awaited<ReturnType<typeof openMenu>>) {
    const entry = component.getByRole("menuitem", { name: /License status/ });
    await expect.element(entry).toBeVisible();
    return entry.element().textContent?.trim();
  }

  beforeEach(() => {
    localStorage.clear();
    vi.mocked(hasGlobalPermission).mockResolvedValue(false);
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  test("offers no license status when the deployment needs no license", async () => {
    // GIVEN
    const license = generateLicenseInfo({ status: "not_required" });

    // WHEN
    const component = await openMenu(license);

    // THEN
    expect(component.getByRole("menuitem", { name: /License status/ }).query()).toBeNull();
  });

  test("shows the days left while the license is valid, counted from the viewer's clock", async () => {
    // GIVEN
    vi.useFakeTimers({ toFake: ["Date"], shouldAdvanceTime: true });
    vi.setSystemTime(new Date("2026-12-04T09:30:00Z"));
    const license = generateEvaluation();

    // WHEN
    const component = await openMenu(license);

    // THEN
    expect(await entryText(component)).toBe("License status27 days left");
  });

  test("shows the label of the situation in a badge when the license is not valid", async () => {
    // GIVEN
    const license = generateEndedEvaluation();

    // WHEN
    const component = await openMenu(license);

    // THEN
    expect(await entryText(component)).toBe("License statusEvaluation ended");
  });

  test.each([
    { case: "a valid license without an end date", license: generateLicensed() },
    { case: "an unknown status", license: generateLicenseInfo({ status: "unknown" }) },
  ])("shows no badge for $case", async ({ license }) => {
    // WHEN
    const component = await openMenu(license);

    // THEN
    expect(await entryText(component)).toBe("License status");
  });

  test("opens the license dialog from the entry", async () => {
    // GIVEN
    const component = await openMenu(generateEndedEvaluation());

    // WHEN
    await component.getByRole("menuitem", { name: /License status/ }).click();

    // THEN
    const dialog = component.getByRole("dialog", { name: "License" });
    await expect.element(dialog.getByText("Deployment ID", { exact: true })).toBeVisible();
  });

  test("offers the license status to a visitor who is not signed in", async () => {
    // GIVEN
    const license = generateEndedEvaluation();

    // WHEN
    const component = await openMenu(license, anonymous);

    // THEN
    await expect.element(component.getByRole("menuitem", { name: /License status/ })).toBeVisible();
  });
});
