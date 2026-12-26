import { InfoIcon } from "lucide-react";
import { describe, expect, test } from "vitest";

import { render } from "../../../../tests/components/render";
import { Notice } from "./notice";

describe("Notice", () => {
  test("gives each variant its own surface, border color and icon", async () => {
    // WHEN
    const component = await render(
      <>
        <Notice variant="info" data-testid="info">
          Information
        </Notice>
        <Notice variant="warning" data-testid="warning">
          Warning text
        </Notice>
        <Notice variant="danger" data-testid="danger">
          Danger text
        </Notice>
      </>
    );

    // THEN
    const info = component.getByTestId("info").element();
    const warning = component.getByTestId("warning").element();
    const danger = component.getByTestId("danger").element();
    const styles = [info, warning, danger].map((element) => getComputedStyle(element));
    expect(new Set(styles.map((style) => style.backgroundColor)).size).toBe(3);
    expect(new Set(styles.map((style) => style.borderColor)).size).toBe(3);
    expect(info.querySelector(".lucide-info")).not.toBeNull();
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
