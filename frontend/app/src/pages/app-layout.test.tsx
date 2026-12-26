import { afterEach, describe, expect, test, vi } from "vitest";

import { useConfig } from "@/entities/config/ui/config-provider";

import { render } from "../../tests/components/render";
import { generateConfigWithInstance } from "../../tests/fake/config";
import { Component as AppLayout } from "./app-layout";

vi.mock("@/entities/config/ui/config-provider");
vi.mock("@/entities/navigation/ui/sidebar/app-sidebar", () => ({
  AppSidebar: () => <nav data-testid="sidebar-stub">sidebar</nav>,
}));
vi.mock("@/entities/license/ui/license-banner", () => ({
  LicenseBanner: () => <section data-testid="license-banner-stub">license</section>,
}));
vi.mock("@/entities/navigation/ui/app-header", () => ({
  AppHeader: () => <header data-testid="header-stub">header</header>,
}));
vi.mock("@/entities/schema-changes/ui/staged-schema-change-banner", () => ({
  StagedSchemaChangeBanner: () => <div data-testid="banner-stub">banner</div>,
}));
vi.mock("react-router", async (importOriginal) => ({
  ...(await importOriginal<typeof import("react-router")>()),
  Outlet: () => <main data-testid="page-stub">page</main>,
}));

describe("AppLayout", () => {
  afterEach(() => {
    vi.resetAllMocks();
  });

  test("renders the staged schema banner, then the page, below the header, in the column next to the sidebar", async () => {
    // GIVEN
    vi.mocked(useConfig).mockReturnValue(generateConfigWithInstance("QA", "RED"));

    // WHEN
    const component = await render(<AppLayout />);

    // THEN
    const header = component.getByTestId("header-stub").element();
    const banner = component.getByTestId("banner-stub").element();
    const page = component.getByTestId("page-stub").element();
    expect(page.parentElement).toBe(header.parentElement);
    expect(header.nextElementSibling).toBe(banner);
    expect(banner.nextElementSibling).toBe(page);
  });

  test("renders the license banner directly above the header", async () => {
    // GIVEN
    vi.mocked(useConfig).mockReturnValue(generateConfigWithInstance("QA", "RED"));

    // WHEN
    const component = await render(<AppLayout />);

    // THEN
    const banner = component.getByTestId("license-banner-stub").element();
    expect(banner.nextElementSibling).toBe(component.getByTestId("header-stub").element());
  });

  test("renders the instance color bar edge to edge above the padded sidebar and header row", async () => {
    // GIVEN
    vi.mocked(useConfig).mockReturnValue(generateConfigWithInstance("QA", "RED"));

    // WHEN
    const component = await render(<AppLayout />);

    // THEN
    const bar = component.getByTestId("instance-color-bar").element();
    const page = bar.parentElement;
    const paddedContent = bar.nextElementSibling;
    expect(page?.firstElementChild).toBe(bar);
    expect(paddedContent?.classList.contains("p-0.5")).toBe(true);
    expect(paddedContent?.contains(component.getByTestId("sidebar-stub").element())).toBe(true);
    expect(paddedContent?.contains(component.getByTestId("header-stub").element())).toBe(true);
  });

  test("renders no color bar when no instance color is set", async () => {
    // GIVEN
    vi.mocked(useConfig).mockReturnValue(generateConfigWithInstance("QA", null));

    // WHEN
    const component = await render(<AppLayout />);

    // THEN
    await expect.element(component.getByTestId("header-stub")).toBeVisible();
    expect(component.getByTestId("instance-color-bar").query()).toBeNull();
  });
});
