import { Menu, MenuItem } from "@infrahub/ui";
import { describe, expect, test } from "vitest";

import type { NodeTargetingDefinition } from "@/entities/groups/domain/model/node-targeting-definition";

import { render } from "../../../../tests/components/render";
import {
  RunForNodeMenuSection,
  type RunForNodeMenuSectionProps,
} from "./run-for-node-menu-section";

const definition = (name: string): NodeTargetingDefinition => ({
  id: `${name}-id`,
  label: name,
  groupId: "core_router-id",
  groupLabel: "core_router",
  isMember: true,
});

const renderSection = (props: Partial<RunForNodeMenuSectionProps> = {}) =>
  render(
    <Menu aria-label="Node actions">
      <RunForNodeMenuSection
        title="Checks"
        isAllowed
        definitions={[]}
        isLoadFailed={false}
        loadFailedLabel="Could not load checks"
        renderItem={(item) => (
          <MenuItem id={item.id} textValue={`Run ${item.label}`}>
            Run {item.label}
          </MenuItem>
        )}
        {...props}
      />
    </Menu>
  );

describe("RunForNodeMenuSection", () => {
  test("lists one item per definition under the title", async () => {
    // WHEN
    const component = await renderSection({
      definitions: [definition("check_device"), definition("check_interfaces")],
    });

    // THEN
    await expect.element(component.getByText("Checks")).toBeVisible();
    await expect
      .element(component.getByRole("menuitem", { name: "Run check_device" }))
      .toBeVisible();
    await expect
      .element(component.getByRole("menuitem", { name: "Run check_interfaces" }))
      .toBeVisible();
  });

  test("stays hidden when the user may not run the definitions", async () => {
    // WHEN
    const component = await renderSection({
      isAllowed: false,
      definitions: [definition("check_device")],
    });

    // THEN
    expect(component.getByText("Checks").query()).toBeNull();
  });

  test("stays hidden when no definition targets the node", async () => {
    // WHEN
    const component = await renderSection({ definitions: [] });

    // THEN
    expect(component.getByText("Checks").query()).toBeNull();
  });

  test("stays hidden while the definitions load", async () => {
    // WHEN
    const component = await renderSection({ definitions: undefined });

    // THEN
    expect(component.getByText("Checks").query()).toBeNull();
  });

  test("shows a disabled item with the failure label when the load fails", async () => {
    // WHEN
    const component = await renderSection({ definitions: undefined, isLoadFailed: true });

    // THEN
    await expect.element(component.getByText("Checks", { exact: true })).toBeVisible();
    await expect
      .element(component.getByRole("menuitem", { name: "Could not load checks" }))
      .toHaveAttribute("aria-disabled", "true");
  });

  test("keeps both failure items when generators and checks fail together", async () => {
    // WHEN
    const component = await render(
      <Menu aria-label="Node actions">
        {["Generators", "Checks"].map((title) => (
          <RunForNodeMenuSection
            key={title}
            title={title}
            isAllowed
            definitions={undefined}
            isLoadFailed
            loadFailedLabel={`Could not load ${title}`}
            renderItem={() => null}
          />
        ))}
      </Menu>
    );

    // THEN
    const generators = component.getByRole("menuitem", { name: "Could not load Generators" });
    const checks = component.getByRole("menuitem", { name: "Could not load Checks" });
    await expect.element(generators).toBeVisible();
    await expect.element(checks).toBeVisible();
    expect(generators.element().getAttribute("data-key")).not.toBe(
      checks.element().getAttribute("data-key")
    );
  });

  test("shows only the failure when a refetch fails after a load", async () => {
    // WHEN
    const component = await renderSection({
      definitions: [definition("check_device")],
      isLoadFailed: true,
    });

    // THEN
    await expect
      .element(component.getByRole("menuitem", { name: "Could not load checks" }))
      .toBeVisible();
    expect(component.getByRole("menuitem", { name: "Run check_device" }).query()).toBeNull();
  });
});
