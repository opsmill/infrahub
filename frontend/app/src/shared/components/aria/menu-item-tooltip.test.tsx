import { Menu, MenuItem } from "@infrahub/ui";
import { act, type ReactElement } from "react";
import { describe, expect, test, vi } from "vitest";
import { userEvent } from "vitest/browser";

import { render } from "../../../../tests/components/render";
import { initPointerTracking } from "../../../../tests/components/utils";

const SCOPE_MESSAGE = "Runs for Fabric-E only";
const NOT_MEMBER_MESSAGE = "Fabric-E is not a member of the target group fabrics";

const renderMenu = (item: ReactElement) =>
  render(
    <Menu aria-label="Node actions" autoFocus="first">
      <MenuItem>Edit</MenuItem>
      {item}
    </Menu>
  );

describe("MenuItem tooltip", () => {
  test("stays hidden on an enabled item that does not opt in", async () => {
    // GIVEN
    const component = await renderMenu(<MenuItem tooltip={SCOPE_MESSAGE}>Run gen-a</MenuItem>);
    await initPointerTracking(component.locator);

    // WHEN
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    try {
      await component.getByRole("menuitem", { name: "Run gen-a" }).hover();
      await act(async () => {
        await vi.runOnlyPendingTimersAsync();
      });
    } finally {
      vi.useRealTimers();
    }

    // THEN
    await expect
      .element(component.getByRole("menuitem", { name: "Run gen-a" }))
      .not.toHaveAccessibleDescription(SCOPE_MESSAGE);
    expect(component.getByRole("tooltip").query()).toBeNull();
    await userEvent.unhover(component.getByRole("menuitem", { name: "Run gen-a" }));
  });

  test("shows on an enabled item that opts in once the pointer has rested on it", async () => {
    // GIVEN
    const component = await renderMenu(
      <MenuItem tooltip={SCOPE_MESSAGE} showTooltipWhenEnabled>
        Run gen-a
      </MenuItem>
    );
    await initPointerTracking(component.locator);

    // WHEN
    await component.getByRole("menuitem", { name: "Run gen-a" }).hover();

    // THEN
    expect(component.getByRole("tooltip").query()).toBeNull();
    await expect.element(component.getByRole("tooltip", { name: SCOPE_MESSAGE })).toBeVisible();
    await userEvent.unhover(component.getByRole("menuitem", { name: "Run gen-a" }));
  });

  test("shows on an enabled item that opts in when it receives keyboard focus", async () => {
    // GIVEN
    const component = await renderMenu(
      <MenuItem tooltip={SCOPE_MESSAGE} showTooltipWhenEnabled>
        Run gen-a
      </MenuItem>
    );
    await expect.element(component.getByRole("menuitem", { name: "Edit" })).toHaveFocus();

    // WHEN
    await userEvent.keyboard("{ArrowDown}");

    // THEN
    await expect.element(component.getByRole("menuitem", { name: "Run gen-a" })).toHaveFocus();
    await expect.element(component.getByRole("tooltip", { name: SCOPE_MESSAGE })).toBeVisible();
    await userEvent.keyboard("{ArrowUp}");
  });

  test("describes an enabled item that opts in with its tooltip text", async () => {
    // WHEN
    const component = await renderMenu(
      <MenuItem tooltip={SCOPE_MESSAGE} showTooltipWhenEnabled>
        Run gen-a
      </MenuItem>
    );

    // THEN
    const item = component.getByRole("menuitem", { name: "Run gen-a", exact: true });
    await expect.element(item).toHaveAccessibleDescription(SCOPE_MESSAGE);
    await expect.element(component.getByText(SCOPE_MESSAGE)).not.toBeVisible();
  });

  test("shows on a disabled item when the pointer rests on it", async () => {
    // GIVEN
    const component = await renderMenu(
      <MenuItem tooltip={NOT_MEMBER_MESSAGE} isDisabled>
        Run gen-a
      </MenuItem>
    );
    await initPointerTracking(component.locator);

    // WHEN
    await component.getByRole("menuitem", { name: "Run gen-a" }).hover();

    // THEN
    await expect
      .element(component.getByRole("tooltip", { name: NOT_MEMBER_MESSAGE }))
      .toBeVisible();
    await userEvent.unhover(component.getByRole("menuitem", { name: "Run gen-a" }));
  });
});
