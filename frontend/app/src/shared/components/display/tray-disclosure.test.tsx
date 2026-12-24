import { describe, expect, it } from "vitest";
import { userEvent } from "vitest/browser";

import { render } from "../../../../tests/components/render";
import { TrayDisclosure } from "./tray-disclosure";

const renderTray = (panelText = "NetOps and Security") =>
  render(
    <TrayDisclosure trigger="2 owners">
      <p>{panelText}</p>
    </TrayDisclosure>
  );

describe("TrayDisclosure", () => {
  it("hides its panel while it is closed", async () => {
    // GIVEN
    const panelText = "Owners of the device";

    // WHEN
    const component = await renderTray(panelText);

    // THEN
    await expect
      .element(component.getByRole("button", { name: "2 owners" }))
      .toHaveAttribute("aria-expanded", "false");
    await expect.element(component.getByText(panelText)).not.toBeVisible();
  });

  it("shows its panel when the trigger is clicked", async () => {
    // GIVEN
    const component = await renderTray();

    // WHEN
    await component.getByRole("button", { name: "2 owners" }).click();

    // THEN
    await expect.element(component.getByText("NetOps and Security")).toBeVisible();
    await expect
      .element(component.getByRole("button", { name: "2 owners" }))
      .toHaveAttribute("aria-expanded", "true");
  });

  it("opens from the keyboard", async () => {
    // GIVEN
    const component = await renderTray();
    await userEvent.tab();

    // WHEN
    await userEvent.keyboard("{Enter}");

    // THEN
    await expect.element(component.getByText("NetOps and Security")).toBeVisible();
  });

  it("hides its panel again when the trigger is clicked twice", async () => {
    // GIVEN
    const component = await renderTray();
    await component.getByRole("button", { name: "2 owners" }).click();
    await expect.element(component.getByText("NetOps and Security")).toBeVisible();

    // WHEN
    await component.getByRole("button", { name: "2 owners" }).click();

    // THEN
    await expect.element(component.getByText("NetOps and Security")).not.toBeVisible();
  });
});
