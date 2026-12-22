import { InfoIcon } from "lucide-react";
import { describe, expect, test } from "vitest";

import { render } from "../../../../tests/components/render";
import { Notice } from "./notice";

describe("Notice", () => {
  test("gives each variant its own surface, border color and icon", async () => {
    // WHEN
    const component = await render(
      <>
        <Notice variant="warning" data-testid="warning">
          Warning text
        </Notice>
        <Notice variant="danger" data-testid="danger">
          Danger text
        </Notice>
      </>
    );

    // THEN
    const warning = component.getByTestId("warning").element();
    const danger = component.getByTestId("danger").element();
    const warningStyle = getComputedStyle(warning);
    const dangerStyle = getComputedStyle(danger);
    expect(warningStyle.backgroundColor).not.toBe(dangerStyle.backgroundColor);
    expect(warningStyle.borderColor).not.toBe(dangerStyle.borderColor);
    expect(warning.querySelector(".lucide-triangle-alert")).not.toBeNull();
    expect(danger.querySelector(".lucide-circle-alert")).not.toBeNull();
  });

  test("shows the icon the caller passes instead of the icon of the variant", async () => {
    // WHEN
    const component = await render(
      <Notice variant="danger" icon={InfoIcon} data-testid="notice">
        Text
      </Notice>
    );

    // THEN
    const notice = component.getByTestId("notice").element();
    expect(notice.querySelector(".lucide-info")).not.toBeNull();
    expect(notice.querySelector(".lucide-circle-alert")).toBeNull();
  });

  test("shows no icon when the caller passes null", async () => {
    // WHEN
    const component = await render(
      <Notice variant="danger" icon={null} data-testid="notice">
        Text
      </Notice>
    );

    // THEN
    expect(component.getByTestId("notice").element().querySelector("svg")).toBeNull();
  });
});
