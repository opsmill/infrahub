import { afterEach, describe, expect, test, vi } from "vitest";
import { userEvent } from "vitest/browser";

import { ReactAriaRouterProvider } from "@/app/providers/react-aria-router-provider";

import { SidebarProvider } from "@/shared/components/layout/sidebar";

import { SidebarMenuSectionObject } from "@/entities/navigation/ui/sidebar/sidebar-menu-section-object";

import { render } from "../../../../../tests/components/render";
import { generateMenuItem, generateMenuItems } from "../../../../../tests/fake/menu";

const items = [
  generateMenuItem({
    label: "Device Management",
    path: "",
    children: [
      generateMenuItem({
        label: "Device",
        children: [generateMenuItem({ label: "Interface" })],
      }),
      generateMenuItem({
        label: "Circuit management",
        path: "",
        children: [generateMenuItem({ label: "Circuit" })],
      }),
      generateMenuItem({ label: "Platform" }),
    ],
  }),
];

const renderSection = (menuItems = items) =>
  render(
    <ReactAriaRouterProvider>
      <SidebarProvider>
        <SidebarMenuSectionObject items={menuItems} />
      </SidebarProvider>
    </ReactAriaRouterProvider>
  );

describe("SidebarMenuSectionObject", () => {
  afterEach(() => {
    localStorage.removeItem("sidebar_state");
    vi.restoreAllMocks();
  });

  test("lists a group's nested items as links, expanded", async () => {
    // GIVEN
    const section = await renderSection();

    // WHEN
    await section.getByRole("button", { name: "Device Management" }).click();

    // THEN
    await expect
      .element(section.getByRole("link", { name: "Device", exact: true }))
      .toHaveAttribute("href", "/objects/Device");
    await expect
      .element(section.getByRole("link", { name: "Interface" }))
      .toHaveAttribute("href", "/objects/Interface");
  });

  test("shows a group without its own page as plain text", async () => {
    // GIVEN
    const section = await renderSection();

    // WHEN
    await section.getByRole("button", { name: "Device Management" }).click();

    // THEN
    await expect.element(section.getByText("Circuit management")).toBeVisible();
    expect(section.getByRole("link", { name: "Circuit management" }).query()).toBeNull();
  });

  test("collapses a nested group without closing the menu", async () => {
    // GIVEN
    const section = await renderSection();
    await section.getByRole("button", { name: "Device Management" }).click();
    await expect.element(section.getByRole("link", { name: "Interface" })).toBeVisible();

    // WHEN
    await section.getByRole("button", { name: "Collapse Device" }).click();

    // THEN
    expect(section.getByRole("link", { name: "Interface" }).query()).toBeNull();
    await expect.element(section.getByRole("link", { name: "Platform" })).toBeVisible();
  });

  test("closes the menu after following a link", async () => {
    // GIVEN
    const section = await renderSection();
    await section.getByRole("button", { name: "Device Management" }).click();

    // WHEN
    await section.getByRole("link", { name: "Platform" }).click();

    // THEN
    await expect.poll(() => window.location.pathname).toBe("/objects/Platform");
    await expect
      .element(section.getByRole("dialog", { name: "Device Management" }))
      .not.toBeInTheDocument();
  });

  test("names the menu after its group when the sidebar is collapsed", async () => {
    // GIVEN
    localStorage.setItem("sidebar_state", "collapsed");
    const section = await renderSection();

    // WHEN
    await section.getByRole("button", { name: "Device Management" }).click();

    // THEN
    await expect.element(section.getByRole("dialog", { name: "Device Management" })).toBeVisible();
  });

  test("opens a menu holding an item without a label without accessibility warnings", async () => {
    // GIVEN
    const warn = vi.spyOn(console, "warn");
    const unlabelled = {
      ...generateMenuItem({ label: "Unlabelled" }),
      label: "",
      name: "Unlabelled",
    };
    const section = await render(
      <ReactAriaRouterProvider>
        <SidebarProvider>
          <SidebarMenuSectionObject
            items={[generateMenuItem({ label: "Organization", children: [unlabelled] })]}
          />
        </SidebarProvider>
      </ReactAriaRouterProvider>
    );

    // WHEN
    await section.getByRole("button", { name: "Organization" }).click();

    // THEN
    await expect.element(section.getByRole("treegrid", { name: "Organization" })).toBeVisible();
    expect(warn).not.toHaveBeenCalledWith(expect.stringContaining("textValue"));
  });

  describe("groups with collapsed set", () => {
    const collapsedItems = [
      generateMenuItem({
        label: "Network",
        path: "",
        children: [
          generateMenuItem({
            label: "Routing",
            path: "",
            collapsed: true,
            children: [
              generateMenuItem({ label: "Router" }),
              generateMenuItem({
                label: "Protocols",
                path: "",
                collapsed: true,
                children: [generateMenuItem({ label: "Bgp" })],
              }),
            ],
          }),
          generateMenuItem({
            label: "Switching",
            path: "",
            children: [generateMenuItem({ label: "Switch" })],
          }),
        ],
      }),
    ];

    test("hides the children of a collapsed group and shows those of its sibling", async () => {
      // GIVEN
      const section = await renderSection(collapsedItems);

      // WHEN
      await section.getByRole("button", { name: "Network" }).click();

      // THEN
      await expect.element(section.getByRole("link", { name: "Switch" })).toBeVisible();
      expect(section.getByRole("link", { name: "Router" }).query()).toBeNull();
    });

    test("shows the children of a collapsed group after selecting its chevron", async () => {
      // GIVEN
      const section = await renderSection(collapsedItems);
      await section.getByRole("button", { name: "Network" }).click();

      // WHEN
      await section.getByRole("button", { name: "Expand Routing" }).click();

      // THEN
      await expect.element(section.getByRole("link", { name: "Router" })).toBeVisible();
    });

    test("keeps a collapsed group collapsed inside an expanded collapsed group", async () => {
      // GIVEN
      const section = await renderSection(collapsedItems);
      await section.getByRole("button", { name: "Network" }).click();

      // WHEN
      await section.getByRole("button", { name: "Expand Routing" }).click();

      // THEN
      await expect.element(section.getByRole("link", { name: "Router" })).toBeVisible();
      expect(section.getByRole("link", { name: "Bgp" }).query()).toBeNull();
    });

    test("collapses the group again after closing and reopening the menu", async () => {
      // GIVEN
      const section = await renderSection(collapsedItems);
      await section.getByRole("button", { name: "Network" }).click();
      await section.getByRole("button", { name: "Expand Routing" }).click();
      await expect.element(section.getByRole("link", { name: "Router" })).toBeVisible();

      // WHEN
      await userEvent.keyboard("{Escape}");
      await expect
        .element(section.getByRole("dialog", { name: "Network" }))
        .not.toBeInTheDocument();
      await section.getByRole("button", { name: "Network" }).click();

      // THEN
      await expect.element(section.getByRole("link", { name: "Switch" })).toBeVisible();
      expect(section.getByRole("link", { name: "Router" }).query()).toBeNull();
    });

    test("shows none of the 15 links of a collapsed group", async () => {
      // GIVEN
      const section = await renderSection([
        generateMenuItem({
          label: "Inventory",
          path: "",
          children: [
            generateMenuItem({
              label: "Devices",
              path: "",
              collapsed: true,
              children: generateMenuItems(15, "Device"),
            }),
          ],
        }),
      ]);

      // WHEN
      await section.getByRole("button", { name: "Inventory" }).click();

      // THEN
      await expect.element(section.getByText("Devices")).toBeVisible();
      expect(section.getByRole("link", { name: /^Device \d+$/ }).elements()).toHaveLength(0);
    });
  });

  describe("collapsed groups holding the current page", () => {
    const buildItems = (routerPath = "/objects/Router") => [
      generateMenuItem({
        label: "Network",
        path: "",
        children: [
          generateMenuItem({
            label: "Routing",
            path: "",
            collapsed: true,
            children: [
              generateMenuItem({ label: "Router", path: routerPath }),
              generateMenuItem({
                label: "Protocols",
                path: "",
                collapsed: true,
                children: [generateMenuItem({ label: "Bgp" })],
              }),
            ],
          }),
          generateMenuItem({
            label: "Filtering",
            path: "",
            collapsed: true,
            children: [generateMenuItem({ label: "Firewall" })],
          }),
        ],
      }),
    ];

    afterEach(() => {
      window.history.pushState({}, "", "/");
    });

    test("expands the group of the item whose list page is open", async () => {
      // GIVEN
      window.history.pushState({}, "", "/objects/Router");
      const section = await renderSection(buildItems());

      // WHEN
      await section.getByRole("button", { name: "Network" }).click();

      // THEN
      await expect.element(section.getByRole("link", { name: "Router" })).toBeVisible();
    });

    test("expands every collapsed group above the current page", async () => {
      // GIVEN
      window.history.pushState({}, "", "/objects/Bgp");
      const section = await renderSection(buildItems());

      // WHEN
      await section.getByRole("button", { name: "Network" }).click();

      // THEN
      await expect.element(section.getByRole("link", { name: "Router" })).toBeVisible();
      await expect.element(section.getByRole("link", { name: "Bgp" })).toBeVisible();
    });

    test("expands the group of the item whose detail page is open", async () => {
      // GIVEN
      window.history.pushState({}, "", "/objects/Router/18a3f2c4-0001");
      const section = await renderSection(buildItems());

      // WHEN
      await section.getByRole("button", { name: "Network" }).click();

      // THEN
      await expect.element(section.getByRole("link", { name: "Router" })).toBeVisible();
    });

    test("matches an item path that carries a query string", async () => {
      // GIVEN
      window.history.pushState({}, "", "/objects/Router");
      const section = await renderSection(buildItems("/objects/Router?filter=1"));

      // WHEN
      await section.getByRole("button", { name: "Network" }).click();

      // THEN
      await expect.element(section.getByRole("link", { name: "Router" })).toBeVisible();
    });

    test("matches an item path that carries a fragment", async () => {
      // GIVEN
      window.history.pushState({}, "", "/objects/Router");
      const section = await renderSection(buildItems("/objects/Router#details"));

      // WHEN
      await section.getByRole("button", { name: "Network" }).click();

      // THEN
      await expect.element(section.getByRole("link", { name: "Router" })).toBeVisible();
    });

    test("matches an item path with a trailing slash on its list page", async () => {
      // GIVEN
      window.history.pushState({}, "", "/objects/Router");
      const section = await renderSection(buildItems("/objects/Router/"));

      // WHEN
      await section.getByRole("button", { name: "Network" }).click();

      // THEN
      await expect.element(section.getByRole("link", { name: "Router" })).toBeVisible();
    });

    test("matches an item path with a trailing slash on a detail page", async () => {
      // GIVEN
      window.history.pushState({}, "", "/objects/Router/18a3f2c4-0001");
      const section = await renderSection(buildItems("/objects/Router/"));

      // WHEN
      await section.getByRole("button", { name: "Network" }).click();

      // THEN
      await expect.element(section.getByRole("link", { name: "Router" })).toBeVisible();
    });

    test("keeps collapsed groups collapsed on a page outside them", async () => {
      // GIVEN
      window.history.pushState({}, "", "/objects/Unrelated");
      const section = await renderSection(buildItems());

      // WHEN
      await section.getByRole("button", { name: "Network" }).click();

      // THEN
      await expect.element(section.getByText("Routing")).toBeVisible();
      expect(section.getByRole("link", { name: "Router" }).query()).toBeNull();
      expect(section.getByRole("link", { name: "Firewall" }).query()).toBeNull();
    });

    test("does not match an item whose path is only a prefix of the current page", async () => {
      // GIVEN
      window.history.pushState({}, "", "/objects/SdwanNtpServer");
      const section = await renderSection(buildItems("/objects/SdwanNtp"));

      // WHEN
      await section.getByRole("button", { name: "Network" }).click();

      // THEN
      await expect.element(section.getByText("Routing")).toBeVisible();
      expect(section.getByRole("link", { name: "Router" }).query()).toBeNull();
    });
  });
});
