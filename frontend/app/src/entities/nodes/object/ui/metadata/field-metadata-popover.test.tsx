import { describe, expect, it, onTestFinished } from "vitest";
import { userEvent } from "vitest/browser";

import { HOVER_REVEAL_AREA } from "@/shared/components/display/hover-reveal";

import { render } from "../../../../../../tests/components/render";
import { visibleOpacity } from "../../../../../../tests/components/utils";
import { generateAttributeSchema } from "../../../../../../tests/fake/schema";
import { FieldMetadataPopover } from "./field-metadata-popover";

describe("FieldMetadataPopover", () => {
  it("names the field in its header, next to its action", async () => {
    // GIVEN
    const component = await render(
      <FieldMetadataPopover
        fieldSchema={generateAttributeSchema({ name: "name", label: "Name" })}
        action={<button type="button">Rename</button>}
      >
        <p>Metadata</p>
      </FieldMetadataPopover>
    );

    // WHEN
    await component.getByRole("button", { name: "View metadata" }).click();

    // THEN
    await expect.element(component.getByText("Name", { exact: true })).toBeVisible();
    await expect.element(component.getByRole("button", { name: "Rename" })).toBeVisible();
  });

  it("shows the action in its header when it has no field", async () => {
    // GIVEN
    const component = await render(
      <FieldMetadataPopover action={<button type="button">Rename</button>}>
        <p>Metadata</p>
      </FieldMetadataPopover>
    );

    // WHEN
    await component.getByRole("button", { name: "View metadata" }).click();

    // THEN
    await expect.element(component.getByRole("button", { name: "Rename" })).toBeVisible();
  });

  describe("revealOnHover", () => {
    const renderInHoverArea = () =>
      render(
        <>
          <button type="button">Start</button>
          <div className={HOVER_REVEAL_AREA}>
            <span>Name</span>
            <FieldMetadataPopover revealOnHover>
              <p>Metadata</p>
            </FieldMetadataPopover>
          </div>
        </>
      );

    const iconOpacity = (button: Element) => visibleOpacity(button.querySelector("iconify-icon"));

    it("shows the icon only while the pointer is over its hover area", async () => {
      // GIVEN
      const component = await renderInHoverArea();
      const button = component.getByRole("button", { name: "View metadata" }).element();
      await userEvent.hover(document.body, { position: { x: 1200, y: 700 } });
      await expect.poll(() => iconOpacity(button)).toBe(0);

      // WHEN
      await component.getByText("Name", { exact: true }).hover();

      // THEN
      await expect.poll(() => iconOpacity(button)).toBe(1);
    });

    it("shows the icon when it receives keyboard focus", async () => {
      // GIVEN
      const component = await renderInHoverArea();
      await component.getByRole("button", { name: "Start" }).click();

      // WHEN
      await userEvent.tab();

      // THEN
      const button = component.getByRole("button", { name: "View metadata" });
      await expect.element(button).toHaveFocus();
      await expect.poll(() => iconOpacity(button.element())).toBe(1);
    });

    it("keeps the icon visible on devices without hover", async () => {
      // GIVEN
      onTestFinished(emulateDeviceWithoutHover());

      // WHEN
      const component = await renderInHoverArea();

      // THEN
      const button = component.getByRole("button", { name: "View metadata" }).element();
      await expect.poll(() => iconOpacity(button)).toBe(1);
    });
  });
});

function emulateDeviceWithoutHover() {
  const changedMedia: Array<[MediaList, string]> = [];

  const visit = (rules: CSSRuleList) => {
    for (const rule of Array.from(rules)) {
      if (rule instanceof CSSMediaRule) {
        const hoverValue = rule.media.mediaText.match(/^\(\s*hover\s*:\s*(none|hover)\s*\)$/)?.[1];
        if (hoverValue) {
          changedMedia.push([rule.media, rule.media.mediaText]);
          rule.media.mediaText = hoverValue === "none" ? "all" : "not all";
        }
      }
      if ("cssRules" in rule) visit((rule as CSSGroupingRule).cssRules);
    }
  };
  for (const sheet of Array.from(document.styleSheets)) visit(sheet.cssRules);

  return () => {
    for (const [media, mediaText] of changedMedia) media.mediaText = mediaText;
  };
}
